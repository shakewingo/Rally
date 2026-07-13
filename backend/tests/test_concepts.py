"""Slow-loop concept consolidation (§6): pure fns + Consolidator integration.

Pure functions have no DB; integration uses real SQLite with qwen.chat faked at the seam.
"""

import json

import pytest

from app import qwen
from app.agent import MemoryAgent, _concept_valence
from app.consolidate import Consolidator, ConsolidationError
from app.models import Change, Status


# ── concept_severity (mean of members; resolved counted ~0) ──────────────────────

def _m(severity, status=Status.ACTIVE):
    return {"severity": severity, "status": status}


def test_concept_severity_empty_is_zero():
    assert Consolidator.concept_severity([]) == 0.0


def test_concept_severity_is_mean_of_members():
    assert Consolidator.concept_severity([_m(0.7)]) == pytest.approx(0.7)
    assert Consolidator.concept_severity([_m(0.5), _m(0.5)]) == pytest.approx(0.5)
    assert Consolidator.concept_severity([_m(0.6), _m(0.3)]) == pytest.approx(0.45)


def test_concept_severity_counts_resolved_as_zero():
    # a fixed member drags the concept down, not up — resolving lowers severity
    assert Consolidator.concept_severity(
        [_m(0.6), _m(0.4, Status.RESOLVED)]
    ) == pytest.approx(0.3)  # (0.6 + 0) / 2


def test_concept_severity_keeps_faded_low_value():
    assert Consolidator.concept_severity(
        [_m(0.6), _m(0.2, Status.FADED)]
    ) == pytest.approx(0.4)  # (0.6 + 0.2) / 2


# ── concept_valence ─────────────────────────────────────────────────────────────

def test_valence_relapsed_member_regressed():
    members = [{"status": Status.ACTIVE, "last_change": Change.RELAPSED}]
    assert _concept_valence(members) == "regressed"


def test_valence_any_active_is_weakness():
    members = [{"status": Status.ACTIVE, "last_change": Change.REINFORCED},
               {"status": Status.RESOLVED, "last_change": Change.RESOLVED}]
    assert _concept_valence(members) == "weakness"


def test_valence_resolving_is_improving():
    members = [{"status": Status.RESOLVING, "last_change": Change.IMPROVING}]
    assert _concept_valence(members) == "improving"


def test_valence_all_settled_is_consolidated():
    members = [{"status": Status.RESOLVED, "last_change": Change.RESOLVED},
               {"status": Status.FADED, "last_change": Change.FADED}]
    assert _concept_valence(members) == "consolidated"


# ── parse_concept_ops ───────────────────────────────────────────────────────────

def test_parse_valid_ops():
    raw = json.dumps({
        "assign": [{"pattern_id": 3, "concept_id": 1}],
        "new_concept": [{"label": "core_engagement", "framework": "trunk_stability",
                         "pattern_ids": [4, 5]}],
    })
    ops = Consolidator.parse_concept_ops(raw, {3, 4, 5}, {1})
    assert ops["assign"] == [{"pattern_id": 3, "concept_id": 1}]
    assert ops["new_concept"][0]["label"] == "core_engagement"
    assert ops["new_concept"][0]["pattern_ids"] == [4, 5]


def test_parse_drops_unknown_ids_and_bad_framework():
    raw = json.dumps({
        "assign": [{"pattern_id": 99, "concept_id": 1}],          # unknown pattern → dropped
        "new_concept": [{"label": "x", "framework": "not_a_framework", "pattern_ids": [4]}],
    })
    ops = Consolidator.parse_concept_ops(raw, {4}, {1})
    assert ops["assign"] == []
    assert ops["new_concept"] == []  # bad framework dropped


def test_parse_strips_fences():
    raw = "```json\n" + json.dumps({"new_concept": [
        {"label": "toss", "framework": "serve_mechanics", "pattern_ids": [1]}]}) + "\n```"
    assert Consolidator.parse_concept_ops(raw, {1}, set())["new_concept"][0]["label"] == "toss"


def test_parse_garbage_raises():
    with pytest.raises(ConsolidationError):
        Consolidator.parse_concept_ops("sorry, no json", set(), set())


# ── Consolidator.run_concepts (real SQLite, qwen faked) ──────────────────────────

def _add_pattern(conn, statement, dimension="general", severity=0.5, status=Status.ACTIVE):
    return conn.execute(
        "INSERT INTO patterns (statement, dimension, severity, status) VALUES (?, ?, ?, ?)",
        (statement, dimension, severity, status),
    ).lastrowid


def _fake_reply(payload):
    return lambda *a, **kw: json.dumps(payload)


def test_run_concepts_noop_when_nothing_unclustered(conn):
    result = Consolidator(conn).run_concepts()
    assert result["diff"] == {"assigned": 0, "created": 0}
    assert result["run_id"] is None


def test_run_concepts_creates_concept_and_aggregates_severity(conn, monkeypatch):
    p1 = _add_pattern(conn, "core is loose", "forehand", 0.5)
    p2 = _add_pattern(conn, "core loose on serve", "serve", 0.5)
    monkeypatch.setattr(qwen, "chat", _fake_reply({
        "new_concept": [{"label": "core_engagement", "framework": "trunk_stability",
                         "pattern_ids": [p1, p2]}],
        "assign": [],
    }))
    diff = Consolidator(conn).run_concepts()["diff"]
    assert diff == {"assigned": 0, "created": 1}
    c = conn.execute("SELECT * FROM concepts").fetchone()
    assert c["label"] == "core_engagement" and c["framework"] == "trunk_stability"
    computed = MemoryAgent(conn).list_concepts()[0]
    assert computed["severity"] == pytest.approx(0.5)  # mean of two 0.5 members (computed on read)
    assert {r["concept_id"] for r in conn.execute("SELECT concept_id FROM patterns")} == {c["id"]}


def test_run_concepts_assigns_to_existing_and_is_sticky(conn, monkeypatch):
    cid = conn.execute(
        "INSERT INTO concepts (label, framework) VALUES ('core_engagement','trunk_stability')"
    ).lastrowid
    already = _add_pattern(conn, "already clustered")
    conn.execute("UPDATE patterns SET concept_id=? WHERE id=?", (cid, already))
    fresh = _add_pattern(conn, "core loose again", "backhand", 0.6)
    # model tries to reassign the clustered one AND assign the fresh one
    monkeypatch.setattr(qwen, "chat", _fake_reply({
        "assign": [{"pattern_id": already, "concept_id": cid},
                   {"pattern_id": fresh, "concept_id": cid}],
        "new_concept": [],
    }))
    diff = Consolidator(conn).run_concepts()["diff"]
    assert diff["assigned"] == 1  # only the fresh, unclustered pattern moved (sticky)
    assert conn.execute("SELECT concept_id FROM patterns WHERE id=?", (fresh,)).fetchone()[0] == cid


def test_run_concepts_logs_provenance_and_survives_failure(conn, monkeypatch):
    _add_pattern(conn, "core loose")
    # a parse failure must not corrupt the graph, and must be logged
    monkeypatch.setattr(qwen, "chat", lambda *a, **kw: "not json at all")
    result = Consolidator(conn).run_concepts()
    assert result["status"] == "failed"
    assert conn.execute("SELECT COUNT(*) FROM concepts").fetchone()[0] == 0
    run = conn.execute("SELECT status FROM concept_runs ORDER BY id DESC LIMIT 1").fetchone()
    assert run["status"] == "failed"
