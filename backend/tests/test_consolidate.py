"""Consolidation: apply_ops state machine (real SQLite, no mocks) + ops parsing.

Per-cell transition logic lives in test_state_machine.py; here we test the DB-facing
apply_ops (evidence routed via `matches`) and parse_ops (the new §5 contract).
"""

import json as _json

import pytest

from app import config, consolidate, db
from app.agent import MemoryAgent
from app.consolidate import Consolidator


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init_db(config.DEV_USER_ID)
    c = db.connect(config.DEV_USER_ID)
    yield c
    c.close()


def _add_session(conn, note="n"):
    return conn.execute(
        "INSERT INTO sessions (raw_note, status) VALUES (?, 'ingested')", (note,)
    ).lastrowid


def _add_obs(conn, session_id, evidence_type="issue", recurrence=0, stroke="serve"):
    return conn.execute(
        "INSERT INTO observations (session_id, stroke, evidence_type, recurrence_marker) "
        "VALUES (?, ?, ?, ?)",
        (session_id, stroke, evidence_type, recurrence),
    ).lastrowid


def _add_pattern(conn, statement="p", dimension="serve", severity=0.5, status="active"):
    return conn.execute(
        "INSERT INTO patterns (statement, dimension, severity, status) VALUES (?, ?, ?, ?)",
        (statement, dimension, severity, status),
    ).lastrowid


def _ops(matches=None, new_patterns=None, ratings=None):
    return {"matches": matches or [], "new_patterns": new_patterns or [],
            "session_ratings": ratings or {}}


# ── apply_ops: creation + evidence routing ───────────────────────────────────

def test_new_pattern_from_observation(conn):
    sid = _add_session(conn)
    oid = _add_obs(conn, sid, "issue")
    diff = Consolidator(conn).apply_ops(_ops(new_patterns=[{"statement": "s", "dimension": "backhand",
                                  "observation_ids": [oid]}]), [sid])
    assert diff["new"] == 1
    row = conn.execute("SELECT severity, status, reinforced_count, evidence_json FROM patterns").fetchone()
    assert (row["severity"], row["status"], row["reinforced_count"]) == (0.5, "active", 1)
    assert row["evidence_json"] == f"[{sid}]"


def test_issue_match_reinforces(conn):
    sid = _add_session(conn)
    pid = _add_pattern(conn, severity=0.5)
    oid = _add_obs(conn, sid, "issue")
    diff = Consolidator(conn).apply_ops(_ops(matches=[{"observation_id": oid, "pattern_id": pid}]), [sid])
    assert diff["reinforced"] == 1
    row = conn.execute("SELECT severity, reinforced_count FROM patterns WHERE id=?", (pid,)).fetchone()
    assert row["severity"] == pytest.approx(0.65) and row["reinforced_count"] == 2


def test_unmatched_pattern_decays(conn):
    sid = _add_session(conn)
    _add_pattern(conn, severity=0.5)
    diff = Consolidator(conn).apply_ops(_ops(), [sid])
    assert diff["fading"] == 1
    assert conn.execute("SELECT severity FROM patterns").fetchone()["severity"] == pytest.approx(0.425)


def test_decay_skips_matched_and_new(conn):
    sid = _add_session(conn)
    p1 = _add_pattern(conn, "p1", "serve", 0.5)
    _add_pattern(conn, "p3", "volley", 0.5)  # untouched
    oid_i = _add_obs(conn, sid, "issue")
    oid_n = _add_obs(conn, sid, "issue")
    Consolidator(conn).apply_ops(_ops(matches=[{"observation_id": oid_i, "pattern_id": p1}],
                   new_patterns=[{"statement": "p2", "dimension": "forehand",
                                  "observation_ids": [oid_n]}]), [sid])
    got = {r["statement"]: r["severity"] for r in conn.execute("SELECT statement, severity FROM patterns")}
    assert got["p1"] == pytest.approx(0.65)   # reinforced
    assert got["p2"] == 0.5                     # brand new
    assert got["p3"] == pytest.approx(0.425)    # untouched → fading


def test_fade_floor_crosses_to_faded(conn):
    sid = _add_session(conn)
    _add_pattern(conn, severity=0.29)
    diff = Consolidator(conn).apply_ops(_ops(), [sid])
    row = conn.execute("SELECT severity, status FROM patterns").fetchone()
    assert row["severity"] == pytest.approx(0.2465) and row["status"] == "faded"
    assert diff["faded"] == 1 and diff["fading"] == 0


def test_issue_on_faded_reactivates(conn):
    sid = _add_session(conn)
    pid = _add_pattern(conn, severity=0.2, status="faded")
    oid = _add_obs(conn, sid, "issue")
    diff = Consolidator(conn).apply_ops(_ops(matches=[{"observation_id": oid, "pattern_id": pid}]), [sid])
    row = conn.execute("SELECT severity, status FROM patterns").fetchone()
    assert row["status"] == "active" and row["severity"] == pytest.approx(0.44)
    assert diff["reactivated"] == 1


def test_issue_on_resolved_relapses(conn):
    sid = _add_session(conn)
    pid = _add_pattern(conn, severity=0.4, status="resolved")
    oid = _add_obs(conn, sid, "issue")
    diff = Consolidator(conn).apply_ops(_ops(matches=[{"observation_id": oid, "pattern_id": pid}]), [sid])
    row = conn.execute("SELECT status, relapse_count FROM patterns").fetchone()
    assert row["status"] == "active" and row["relapse_count"] == 1
    assert diff["relapsed"] == 1


def test_improvement_moves_to_resolving(conn):
    sid = _add_session(conn)
    pid = _add_pattern(conn, severity=0.6)
    oid = _add_obs(conn, sid, "improvement")
    diff = Consolidator(conn).apply_ops(_ops(matches=[{"observation_id": oid, "pattern_id": pid}]), [sid])
    assert diff["improving"] == 1
    assert conn.execute("SELECT status FROM patterns").fetchone()["status"] == "resolving"


def test_neutral_only_session_creates_no_pattern(conn):
    # Neutral observations carry no signal about a weakness → they never reach the proposer,
    # so a session of nothing but neutral notes seeds zero patterns and leaves memory bare.
    sid = _add_session(conn)
    _add_obs(conn, sid, "neutral")
    _add_obs(conn, sid, "neutral", stroke="backhand")
    diff = Consolidator(conn).run_pattern()["diff"]
    assert diff["new"] == 0
    assert conn.execute("SELECT COUNT(*) c FROM patterns").fetchone()["c"] == 0


def test_neutral_only_session_still_decays_existing(conn):
    # With no valenced observations the proposer is skipped, but the decay pass still runs:
    # an unmatched active pattern fades exactly as it would on an empty run.
    sid = _add_session(conn)
    _add_pattern(conn, severity=0.5)
    _add_obs(conn, sid, "neutral")
    diff = Consolidator(conn).run_pattern()["diff"]
    assert diff["fading"] == 1
    assert conn.execute("SELECT severity FROM patterns").fetchone()["severity"] == pytest.approx(0.425)


def test_ewma_score(conn):
    sid = _add_session(conn)
    Consolidator(conn).apply_ops(_ops(ratings={"backhand": 40}), [sid])
    score = conn.execute("SELECT score FROM dimension_scores WHERE dimension='backhand'").fetchone()["score"]
    assert score == 46.5
    assert conn.execute("SELECT COUNT(*) c FROM score_history").fetchone()["c"] == 1


def test_three_reinforcements_reach_083(conn):
    sid = _add_session(conn)
    pid = _add_pattern(conn, "p", "backhand", 0.5)
    oid = _add_obs(conn, sid, "issue")
    for _ in range(3):
        Consolidator(conn).apply_ops(_ops(matches=[{"observation_id": oid, "pattern_id": pid}]), [sid])
    assert round(conn.execute("SELECT severity FROM patterns").fetchone()["severity"], 2) == 0.83


def test_never_reinforced_fades_in_five_runs(conn):
    sid = _add_session(conn)
    _add_pattern(conn, severity=0.5)
    for _ in range(5):
        Consolidator(conn).apply_ops(_ops(), [sid])
    assert conn.execute("SELECT status FROM patterns").fetchone()["status"] == "faded"


def test_last_change_recorded_per_event(conn):
    sid = _add_session(conn)
    p_reinf = _add_pattern(conn, "p_reinf", "backhand", 0.5)
    _add_pattern(conn, "p_decay", "serve", 0.5)                       # untouched
    p_relapse = _add_pattern(conn, "p_relapse", "slice", 0.5, status="resolved")
    oid_i = _add_obs(conn, sid, "issue")
    oid_n = _add_obs(conn, sid, "issue")
    oid_r = _add_obs(conn, sid, "issue")
    Consolidator(conn).apply_ops(_ops(matches=[{"observation_id": oid_i, "pattern_id": p_reinf},
                            {"observation_id": oid_r, "pattern_id": p_relapse}],
                   new_patterns=[{"statement": "p_new", "dimension": "volley",
                                  "observation_ids": [oid_n]}]), [sid])
    ch = {r["statement"]: r["last_change"] for r in conn.execute("SELECT statement, last_change FROM patterns")}
    assert ch["p_reinf"] == "reinforced"
    assert ch["p_new"] == "new"
    assert ch["p_decay"] == "fading"
    assert ch["p_relapse"] == "relapsed"


# ── memory reads (pure SQL) ──────────────────────────────────────────────────

def test_list_patterns_includes_tag(conn):
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status,reinforced_count,last_change) VALUES ('a','backhand',0.7,'active',3,'reinforced')")
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status,reinforced_count,last_change) VALUES ('b','serve',0.4,'active',1,'fading')")
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status,reinforced_count,last_change) VALUES ('c','slice',0.5,'active',1,'new')")
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status,last_change) VALUES ('d','volley',0.8,'resolved','resolved')")
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status,last_change) VALUES ('e','forehand',0.55,'resolving','improving')")
    tags = {p["statement"]: p["tag"] for p in MemoryAgent(conn).list_patterns()}
    assert tags == {"a": "reinforced", "b": "fading", "c": "new", "d": "resolved", "e": "resolving"}


def test_get_scores_overall_mean_and_no_focus(conn):
    s = MemoryAgent(conn).get_scores()
    assert len(s["dimensions"]) == 6
    assert s["overall"] == 50.0
    assert "focus" not in s  # focus moved to its own endpoint (get_focus)
    assert s["dimensions"][0]["delta"] == 0.0


# Root-cause focus is now framework-based (memory.pick_focus_framework over the framework
# axis); it is covered in tests/test_frameworks.py.


def test_list_patterns_hides_faded_by_default(conn):
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status) VALUES ('a','serve',0.7,'active')")
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status) VALUES ('f','volley',0.1,'faded')")
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status,evidence_json) VALUES ('r','slice',0.8,'resolved','[1,2]')")
    default = MemoryAgent(conn).list_patterns()
    assert {p["statement"] for p in default} == {"a", "r"}
    assert default[0]["severity"] >= default[-1]["severity"]
    with_faded = MemoryAgent(conn).list_patterns(include_faded=True)
    assert {p["statement"] for p in with_faded} == {"a", "f", "r"}
    assert next(p for p in default if p["statement"] == "r")["seen"] == 2


# ── parse_ops (new §5 contract) ──────────────────────────────────────────────

def test_parse_ops_valid():
    raw = _json.dumps({
        "matches": [{"observation_id": 5, "pattern_id": 3}],
        "new_patterns": [{"statement": "s", "dimension": "backhand", "observation_ids": [6]}],
        "session_ratings": {"backhand": 40},
    })
    ops = Consolidator.parse_ops(raw, {3}, {5, 6})
    assert ops["matches"] == [{"observation_id": 5, "pattern_id": 3}]
    assert ops["new_patterns"] == [{"statement": "s", "dimension": "backhand", "observation_ids": [6]}]
    assert ops["session_ratings"] == {"backhand": 40.0}


def test_parse_ops_strips_fences():
    raw = '```json\n{"matches":[],"new_patterns":[],"session_ratings":{}}\n```'
    assert Consolidator.parse_ops(raw, set(), set()) == {
        "matches": [], "new_patterns": [], "session_ratings": {}}


def test_parse_ops_missing_keys_default_empty():
    assert Consolidator.parse_ops("{}", set(), set()) == {
        "matches": [], "new_patterns": [], "session_ratings": {}}


def test_parse_ops_drops_unknown_and_duplicate_ids():
    raw = _json.dumps({
        "matches": [{"observation_id": 5, "pattern_id": 3},
                    {"observation_id": 5, "pattern_id": 9},   # pattern 9 unknown
                    {"observation_id": 99, "pattern_id": 3}],  # obs 99 unknown
        "new_patterns": [{"statement": "s", "dimension": "serve", "observation_ids": [6, 77]}],
    })
    ops = Consolidator.parse_ops(raw, {3}, {5, 6})
    assert ops["matches"] == [{"observation_id": 5, "pattern_id": 3}]
    assert ops["new_patterns"][0]["observation_ids"] == [6]


def test_parse_ops_unknown_dimension_becomes_general():
    raw = _json.dumps({"new_patterns": [{"statement": "s", "dimension": "dropshot"}]})
    assert Consolidator.parse_ops(raw, set(), set())["new_patterns"][0]["dimension"] == "general"


def test_parse_ops_drops_blank_statement():
    raw = _json.dumps({"new_patterns": [{"statement": "  ", "dimension": "serve"}]})
    assert Consolidator.parse_ops(raw, set(), set())["new_patterns"] == []


def test_parse_ops_ratings_drop_general_and_clamp():
    raw = _json.dumps({"session_ratings": {"backhand": 150, "general": 50, "serve": -5}})
    assert Consolidator.parse_ops(raw, set(), set())["session_ratings"] == {"backhand": 100.0, "serve": 0.0}


def test_parse_ops_garbage_raises():
    with pytest.raises(consolidate.ConsolidationError):
        Consolidator.parse_ops("hello not json", set(), set())


def test_parse_ops_non_dict_raises():
    with pytest.raises(consolidate.ConsolidationError):
        Consolidator.parse_ops("[1,2,3]", set(), set())
