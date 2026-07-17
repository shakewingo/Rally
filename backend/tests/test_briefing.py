"""Briefing context assembly + generation (real SQLite; mock only at qwen.chat)."""

import json

import pytest

from app import config, db, qwen
from app.agent import MemoryAgent


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init_db(config.DEV_USER_ID)
    c = db.connect(config.DEV_USER_ID)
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
    deltas = MemoryAgent(conn).recent_score_deltas()
    assert deltas["backhand"] == -6.0
    assert deltas["serve"] == 0.0     # only one point
    assert deltas["volley"] == 0.0    # no points


def test_assemble_context(conn):
    sid = _add_session(conn)
    # active patterns (severity desc, capped), a faded (excluded), a resolved (win)
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status,evidence_json) VALUES ('slice floats long','backhand',0.82,'active','[1,2,3,4,5]')")
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status) VALUES ('weak second serve','serve',0.6,'active')")
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status) VALUES ('old thing','volley',0.1,'faded')")
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status) VALUES ('net rushing fixed','volley',0.7,'resolved')")
    conn.execute("UPDATE dimension_scores SET score=38 WHERE dimension='backhand'")
    conn.execute("INSERT INTO score_history (session_id, dimension, score) VALUES (?, 'backhand', 42)", (sid,))
    conn.execute("INSERT INTO score_history (session_id, dimension, score) VALUES (?, 'backhand', 38)", (sid,))

    ctx = MemoryAgent(conn).briefing_context()
    statements = [p["statement"] for p in ctx["patterns"]["active"]]
    assert statements == ["slice floats long", "weak second serve"]   # severity desc, active only
    assert "old thing" not in statements                              # faded excluded
    assert ctx["patterns"]["active"][0]["seen"] == 5
    assert ctx["focus"]["framework"] is None                          # no concepts → no framework focus
    assert [r["statement"] for r in ctx["patterns"]["resolved"]] == ["net rushing fixed"]
    bh = next(s for s in ctx["scores"] if s["dimension"] == "backhand")
    assert bh["score"] == 38 and bh["delta"] == -4.0
    assert len(ctx["scores"]) == 6


def test_briefing_packet_renders_without_raw_notes(conn):
    _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status) VALUES ('slice floats long','backhand',0.82,'active')")
    text = qwen.render_prompt("briefing_user.jinja", ctx=MemoryAgent(conn).briefing_context())
    assert "slice floats long" in text
    assert "backhand" in text
    assert isinstance(text, str)


def _fake_brief(prompt, *, system=None, model=None, thinking=False):
    return "Focus on your backhand slice today; take it earlier. Lean on your serve."


def test_generate_briefing_stores_and_returns(conn, monkeypatch):
    _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status,evidence_json) VALUES ('slice floats long','backhand',0.82,'active','[1,2]')")
    monkeypatch.setattr(qwen, "chat", _fake_brief)
    out = MemoryAgent(conn).brief()
    assert out["content"].startswith("Focus on your backhand")
    assert out["grounded_in"]["patterns"]["active"][0]["seen"] == 2
    assert isinstance(out["briefing_id"], int)
    row = conn.execute("SELECT content, context_json FROM briefings WHERE id=?", (out["briefing_id"],)).fetchone()
    assert row["content"] == out["content"]
    assert json.loads(row["context_json"])["patterns"]["active"][0]["statement"] == "slice floats long"


def test_latest_briefing(conn, monkeypatch):
    assert MemoryAgent(conn).latest_brief() is None
    _add_session(conn)
    monkeypatch.setattr(qwen, "chat", _fake_brief)
    MemoryAgent(conn).brief()
    latest = MemoryAgent(conn).latest_brief()
    assert latest["content"].startswith("Focus on your backhand")
    assert "grounded_in" in latest
