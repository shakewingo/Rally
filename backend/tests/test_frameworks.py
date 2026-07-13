"""Framework axis (§7): health = inverse of severity, root-cause focus, computed on read."""

import json

import pytest

from app import qwen
from app.consolidate import Consolidator
from app.agent import MemoryAgent, _pick_focus_framework
from app.models import FRAMEWORKS, Status


def _pattern(conn, statement, severity=0.5, status=Status.ACTIVE, concept_id=None,
             last_change=None, dimension="general"):
    return conn.execute(
        "INSERT INTO patterns (statement, dimension, severity, status, concept_id, last_change) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (statement, dimension, severity, status, concept_id, last_change),
    ).lastrowid


def _concept(conn, label, framework):
    return conn.execute(
        "INSERT INTO concepts (label, framework) VALUES (?, ?)", (label, framework)
    ).lastrowid


def _fw(conn, name):
    return next(f for f in MemoryAgent(conn).framework_health() if f["framework"] == name)


def test_health_is_inverse_of_severity(conn):
    c = _concept(conn, "core_engagement", "trunk_stability")
    _pattern(conn, "core loose", severity=0.6, concept_id=c)
    f = _fw(conn, "trunk_stability")
    assert f["severity"] == pytest.approx(0.6)
    assert f["health"] == pytest.approx(40.0)          # 100 × (1 − 0.6)
    assert f["band"] == "weakness"


def test_resolved_member_lifts_health(conn):
    c = _concept(conn, "core_engagement", "trunk_stability")
    _pattern(conn, "core loose", severity=0.6, status=Status.ACTIVE, concept_id=c)
    _pattern(conn, "core fixed", severity=0.6, status=Status.RESOLVED, concept_id=c)
    f = _fw(conn, "trunk_stability")
    assert f["severity"] == pytest.approx(0.3)          # (0.6 + 0)/2 — resolved counts ~0
    assert f["health"] == pytest.approx(70.0)


def test_empty_framework_is_fully_healthy(conn):
    f = _fw(conn, "serve_mechanics")
    assert f["health"] == 100.0 and f["band"] == "consolidated"


def test_health_recomputes_on_read_when_member_decays(conn):
    # compute-on-read: decaying a member drops framework health with NO slow (concept) run
    c = _concept(conn, "core_engagement", "trunk_stability")
    pid = _pattern(conn, "core loose", severity=0.6, concept_id=c)
    assert _fw(conn, "trunk_stability")["health"] == pytest.approx(40.0)
    conn.execute("UPDATE patterns SET severity=0.2, status='faded' WHERE id=?", (pid,))
    f = _fw(conn, "trunk_stability")
    assert f["severity"] == pytest.approx(0.2)          # reflects the decay immediately
    assert f["health"] == pytest.approx(80.0)
    assert f["band"] == "consolidated"                  # no active member left


def test_focus_is_lowest_health_live_framework(conn):
    c1 = _concept(conn, "core", "trunk_stability")
    _pattern(conn, "core loose", severity=0.8, concept_id=c1)       # health 20
    c2 = _concept(conn, "rotation", "kinetic_chain")
    _pattern(conn, "late turn", severity=0.4, concept_id=c2)        # health 60
    assert _pick_focus_framework(MemoryAgent(conn).framework_health())["framework"] == "trunk_stability"


def test_focus_none_when_no_live_weakness(conn):
    c = _concept(conn, "core", "trunk_stability")
    _pattern(conn, "core fixed", severity=0.6, status=Status.RESOLVED, concept_id=c)
    assert _pick_focus_framework(MemoryAgent(conn).framework_health()) is None


def test_stroke_focus_prefers_weakest_dimension_with_patterns(conn):
    # competition is lowest by score but carries no active patterns; slice is next-lowest
    # and has one — focus should surface slice so the "why" evidence is non-empty.
    conn.execute("UPDATE dimension_scores SET score=43 WHERE dimension='competition'")
    conn.execute("UPDATE dimension_scores SET score=46 WHERE dimension='slice'")
    _pattern(conn, "slice sails long on deep balls", severity=0.7, dimension="slice")
    stroke = MemoryAgent(conn).get_focus()["stroke"]
    assert stroke["dimension"] == "slice"
    assert [p["statement"] for p in stroke["top_patterns"]] == ["slice sails long on deep balls"]


def test_stroke_focus_falls_back_to_lowest_when_no_dimension_has_patterns(conn):
    conn.execute("UPDATE dimension_scores SET score=43 WHERE dimension='competition'")
    stroke = MemoryAgent(conn).get_focus()["stroke"]
    assert stroke["dimension"] == "competition"
    assert stroke["top_patterns"] == []


def test_trend_from_snapshots(conn):
    conn.execute("INSERT INTO framework_score_history (framework, health) VALUES ('trunk_stability', 40)")
    conn.execute("INSERT INTO framework_score_history (framework, health) VALUES ('trunk_stability', 55)")
    assert _fw(conn, "trunk_stability")["trend"] == pytest.approx(15.0)


def test_run_concepts_snapshots_one_health_point_per_framework(conn, monkeypatch):
    p = _pattern(conn, "core loose", severity=0.6)  # unclustered active
    monkeypatch.setattr(qwen, "chat", lambda *a, **kw: json.dumps(
        {"new_concept": [{"label": "core", "framework": "trunk_stability", "pattern_ids": [p]}],
         "assign": []}))
    Consolidator(conn).run_concepts()
    assert conn.execute("SELECT COUNT(*) FROM framework_score_history").fetchone()[0] == len(FRAMEWORKS)
