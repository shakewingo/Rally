"""End-to-end state-machine arcs from the real corpus (§12), driven through apply_ops
with synthetic typed observations — no live LLM. Validates the two ground-truth stories.
"""

import pytest

from app import config, db
from app.consolidate import Consolidator


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init_db(config.DEV_USER_ID)
    c = db.connect(config.DEV_USER_ID)
    yield c
    c.close()


def _session(conn):
    return conn.execute("INSERT INTO sessions (raw_note, status) VALUES ('n','ingested')").lastrowid


def _obs(conn, sid, evidence_type, recurrence=0):
    return conn.execute(
        "INSERT INTO observations (session_id, stroke, evidence_type, recurrence_marker) "
        "VALUES (?, 'general', ?, ?)",
        (sid, evidence_type, recurrence),
    ).lastrowid


def _run_new(conn, evidence_type):
    """One session that births a new pattern from a single observation; returns its id."""
    sid = _session(conn)
    oid = _obs(conn, sid, evidence_type)
    Consolidator(conn).apply_ops({"matches": [], "session_ratings": {},
                                 "new_patterns": [{"statement": "p", "dimension": "general",
                                                   "observation_ids": [oid]}]}, [sid])
    return conn.execute("SELECT id FROM patterns ORDER BY id DESC LIMIT 1").fetchone()["id"]


def _run_match(conn, pid, evidence_type, recurrence=0):
    """One session whose observation matches an existing pattern."""
    sid = _session(conn)
    oid = _obs(conn, sid, evidence_type, recurrence)
    Consolidator(conn).apply_ops({"matches": [{"observation_id": oid, "pattern_id": pid}],
                                 "new_patterns": [], "session_ratings": {}}, [sid])


def _pattern(conn, pid):
    return conn.execute(
        "SELECT status, last_change, severity, relapse_count FROM patterns WHERE id=?", (pid,)
    ).fetchone()


def test_shoulder_stability_arc_ends_in_relapse(conn):
    """lesson 46→47: improvement to 'resolving/resolved', then '又不稳啦' issue+recurrence → relapse."""
    pid = _run_new(conn, "issue")          # first fault → active
    _run_match(conn, pid, "improvement")   # "找到平衡感" → resolving
    _run_match(conn, pid, "improvement")   # confirmed (K=2, S=2) → resolved
    assert _pattern(conn, pid)["status"] == "resolved"
    _run_match(conn, pid, "issue", recurrence=1)  # "又回去啦" → relapse
    r = _pattern(conn, pid)
    assert r["status"] == "active"
    assert r["last_change"] == "relapsed"
    assert r["relapse_count"] == 1


def test_core_engagement_arc_becomes_maintenance_fade(conn):
    """lesson 16 issue then a long reminder-only streak → drifts to fading (automatic),
    never hard-resolved, never relapsed."""
    pid = _run_new(conn, "issue")                 # "核心是散的" → active, 0.5
    for _ in range(2):                             # held (runs_since_last_issue < M)
        _run_match(conn, pid, "reminder")
    assert _pattern(conn, pid)["severity"] == pytest.approx(0.5)
    for _ in range(3):                             # reminder-only streak ≥ M → gentle decay
        _run_match(conn, pid, "reminder")
    r = _pattern(conn, pid)
    assert r["status"] == "active"                 # still on the report, not gone
    assert r["last_change"] == "fading"            # becoming automatic
    assert r["severity"] < 0.5
    assert r["relapse_count"] == 0
