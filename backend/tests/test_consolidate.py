"""Tier 2/3 memory math (pure, real SQLite — no mocks) + ops parsing."""

import pytest

from app import config, db, memory


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.init_db()
    c = db.connect()
    yield c
    c.close()


def _add_session(conn, note="n"):
    cur = conn.execute(
        "INSERT INTO sessions (raw_note, status) VALUES (?, 'ingested')", (note,)
    )
    return cur.lastrowid


def _ops(new_patterns=None, strengthen=None, resolve=None, ratings=None):
    return {
        "new_patterns": new_patterns or [],
        "strengthen": strengthen or [],
        "resolve": resolve or [],
        "session_ratings": ratings or {},
    }


def test_apply_new_pattern(conn):
    sid = _add_session(conn)
    diff = memory.apply_ops(
        conn, _ops(new_patterns=[{"statement": "s", "dimension": "backhand"}]), [sid]
    )
    assert diff["new"] == 1
    row = conn.execute(
        "SELECT strength, status, reinforced_count, evidence_json FROM patterns"
    ).fetchone()
    assert row["strength"] == 0.5
    assert row["status"] == "active"
    assert row["reinforced_count"] == 1
    assert row["evidence_json"] == f"[{sid}]"


def test_apply_strengthen(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement, dimension, strength) VALUES ('p','backhand',0.5)")
    diff = memory.apply_ops(conn, _ops(strengthen=[1]), [sid])
    assert diff["reinforced"] == 1
    row = conn.execute("SELECT strength, reinforced_count FROM patterns WHERE id=1").fetchone()
    assert row["strength"] == 0.65
    assert row["reinforced_count"] == 2


def test_apply_decay_untouched(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement, dimension, strength) VALUES ('p','serve',0.5)")
    diff = memory.apply_ops(conn, _ops(), [sid])
    assert diff["decayed"] == 1
    assert conn.execute("SELECT strength FROM patterns").fetchone()["strength"] == 0.425


def test_decay_skips_touched(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p1','serve',0.5)")
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p3','volley',0.5)")
    memory.apply_ops(
        conn,
        _ops(new_patterns=[{"statement": "p2", "dimension": "forehand"}], strengthen=[1]),
        [sid],
    )
    got = {r["statement"]: r["strength"] for r in conn.execute("SELECT statement, strength FROM patterns")}
    assert got["p1"] == 0.65   # strengthened, not decayed
    assert got["p2"] == 0.5    # brand new, not decayed
    assert got["p3"] == 0.425  # untouched, decayed


def test_fade_floor(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p','serve',0.29)")
    diff = memory.apply_ops(conn, _ops(), [sid])
    row = conn.execute("SELECT strength, status FROM patterns").fetchone()
    assert row["strength"] == pytest.approx(0.2465)
    assert row["status"] == "faded"
    assert diff["faded"] == 1


def test_strengthen_reactivates_faded(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength,status) VALUES ('p','serve',0.2,'faded')")
    memory.apply_ops(conn, _ops(strengthen=[1]), [sid])
    row = conn.execute("SELECT strength, status FROM patterns").fetchone()
    assert row["status"] == "active"
    assert row["strength"] == pytest.approx(0.44)


def test_resolve(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p','serve',0.5)")
    diff = memory.apply_ops(conn, _ops(resolve=[{"pattern_id": 1, "evidence": "fixed"}]), [sid])
    assert diff["resolved"] == 1
    assert conn.execute("SELECT status FROM patterns").fetchone()["status"] == "resolved"


def test_ewma_score(conn):
    sid = _add_session(conn)
    memory.apply_ops(conn, _ops(ratings={"backhand": 40}), [sid])
    score = conn.execute("SELECT score FROM dimension_scores WHERE dimension='backhand'").fetchone()["score"]
    assert score == 46.5
    assert conn.execute("SELECT COUNT(*) c FROM score_history").fetchone()["c"] == 1


def test_three_reinforcements_reach_083(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p','backhand',0.5)")
    for _ in range(3):
        memory.apply_ops(conn, _ops(strengthen=[1]), [sid])
    strength = conn.execute("SELECT strength FROM patterns").fetchone()["strength"]
    assert round(strength, 2) == 0.83


def test_never_reinforced_fades_in_five_runs(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p','serve',0.5)")
    for _ in range(5):
        memory.apply_ops(conn, _ops(), [sid])
    assert conn.execute("SELECT status FROM patterns").fetchone()["status"] == "faded"
