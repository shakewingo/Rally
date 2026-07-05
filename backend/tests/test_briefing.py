"""Briefing context assembly + generation (real SQLite; mock only at qwen.chat)."""

import json

import pytest

from app import config, db, memory, qwen


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.init_db()
    c = db.connect()
    yield c
    c.close()


def _add_session(conn):
    return conn.execute("INSERT INTO sessions (raw_note, status) VALUES ('n','ingested')").lastrowid


def test_recent_score_deltas(conn):
    sid = _add_session(conn)
    # two history points for backhand: 50 -> 44 (delta -6); one point for serve (delta 0)
    conn.execute("INSERT INTO score_history (session_id, dimension, score) VALUES (?, 'backhand', 50)", (sid,))
    conn.execute("INSERT INTO score_history (session_id, dimension, score) VALUES (?, 'backhand', 44)", (sid,))
    conn.execute("INSERT INTO score_history (session_id, dimension, score) VALUES (?, 'serve', 70)", (sid,))
    deltas = memory.recent_score_deltas(conn)
    assert deltas["backhand"] == -6.0
    assert deltas["serve"] == 0.0     # only one point
    assert deltas["volley"] == 0.0    # no points
