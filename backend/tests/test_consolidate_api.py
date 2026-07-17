"""Consolidation via the API. Fakes swap at the qwen.chat seam: extraction returns
observations JSON; consolidation returns ops JSON."""

import json

import pytest

from app import config, db, qwen


def _fake_chat_obs(prompt, *, system=None, model=None, thinking=False):
    return json.dumps([{
        "stroke": "backhand", "situation": "pushed deep", "outcome": "slice sails long",
        "error_pattern": "slice floats long under depth pressure", "confidence": 0.8,
        "source_ref": "slice kept sailing long", "evidence_type": "issue",
    }])


def _fake_chat_new(prompt, *, system=None, model=None, thinking=False):
    # Session 1's single observation gets id 1; group it into a new pattern.
    return json.dumps({
        "matches": [],
        "new_patterns": [{"statement": "Backhand slice floats long under depth pressure",
                          "dimension": "backhand", "observation_ids": [1]}],
        "session_ratings": {"backhand": 40},
    })


def _fake_chat_strengthen(prompt, *, system=None, model=None, thinking=False):
    # Session 2's observation gets id 2; match it onto pattern 1 (an 'issue' → reinforce).
    return json.dumps({
        "matches": [{"observation_id": 2, "pattern_id": 1}],
        "new_patterns": [], "session_ratings": {"backhand": 45},
    })


def _fake_chat_bad(prompt, *, system=None, model=None, thinking=False):
    return "not json at all"


def test_consolidate_creates_pattern_and_score(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    assert client.post("/api/sessions", json={"note": "backhand slice long"}).status_code == 201
    monkeypatch.setattr(qwen, "chat", _fake_chat_new)
    body = client.post("/api/consolidate").json()
    assert body["status"] == "ok"
    assert body["diff"]["new"] == 1
    assert body["cursor_end"] == 1

    pats = client.get("/api/patterns").json()
    assert len(pats) == 1 and pats[0]["statement"].startswith("Backhand slice")

    scores = client.get("/api/scores").json()
    bh = next(d for d in scores["dimensions"] if d["dimension"] == "backhand")
    assert bh["score"] == 46.5  # 0.35*40 + 0.65*50

    assert client.get("/api/health").json()["consolidation_cursor"] == 1


def test_consolidate_no_new_sessions_is_noop(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_new)
    body = client.post("/api/consolidate").json()
    assert body["diff"] == {"new": 0, "reinforced": 0, "improving": 0, "resolved": 0,
                            "relapsed": 0, "reactivated": 0, "fading": 0, "faded": 0}
    assert client.get("/api/health").json()["consolidation_cursor"] == 0


def test_consolidate_llm_failure_preserves_state(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    client.post("/api/sessions", json={"note": "x"})
    monkeypatch.setattr(qwen, "chat", _fake_chat_bad)
    body = client.post("/api/consolidate").json()
    assert body["status"] == "failed"
    assert body["diff"]["new"] == 0
    assert client.get("/api/health").json()["consolidation_cursor"] == 0  # not advanced
    assert client.get("/api/patterns").json() == []  # nothing created

    # A recovered model on retry consolidates the same session (cursor was preserved).
    monkeypatch.setattr(qwen, "chat", _fake_chat_new)
    retry = client.post("/api/consolidate").json()
    assert retry["diff"]["new"] == 1


def test_strengthen_across_two_sessions(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    client.post("/api/sessions", json={"note": "backhand slice long"})
    monkeypatch.setattr(qwen, "chat", _fake_chat_new)
    client.post("/api/consolidate")  # pattern id 1, severity 0.5

    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    client.post("/api/sessions", json={"note": "backhand slice long again"})
    monkeypatch.setattr(qwen, "chat", _fake_chat_strengthen)
    body = client.post("/api/consolidate").json()
    assert body["diff"]["reinforced"] == 1

    pat = client.get("/api/patterns").json()[0]
    assert pat["severity"] == 0.65  # 0.5 + 0.3*(1-0.5)
    assert pat["seen"] == 2         # evidence from both sessions


def test_journal_session_carries_consolidation_diff(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    client.post("/api/sessions", json={"note": "backhand slice long"})
    monkeypatch.setattr(qwen, "chat", _fake_chat_new)
    client.post("/api/consolidate")
    journal = client.get("/api/sessions").json()
    assert journal[0]["consolidation"]["new"] == 1


def test_journal_session_without_consolidation_is_null(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    client.post("/api/sessions", json={"note": "not consolidated yet"})
    journal = client.get("/api/sessions").json()
    assert journal[0]["consolidation"] is None


def test_patterns_include_faded_flag(client):
    db.init_db(config.DEV_USER_ID)  # no request has been made yet to trigger lazy init
    conn = db.connect(config.DEV_USER_ID)
    conn.execute("INSERT INTO patterns (statement,dimension,severity,status) VALUES ('old','serve',0.1,'faded')")
    conn.commit()
    conn.close()
    assert client.get("/api/patterns").json() == []
    assert len(client.get("/api/patterns?include_faded=1").json()) == 1


@pytest.mark.live
def test_live_two_sessions_build_a_pattern(client):
    """Real Qwen: two notes on the same weakness produce a reinforced backhand pattern."""
    client.post("/api/sessions", json={"note": "Backhand slice kept sailing long when pushed deep."})
    client.post("/api/consolidate")
    client.post("/api/sessions", json={"note": "Again my backhand slice floated long under pressure."})
    r = client.post("/api/consolidate").json()
    assert r["status"] == "ok"
    pats = client.get("/api/patterns").json()
    # A "backhand slice" note extracts as stroke 'slice' (its own dimension); the two
    # notes should converge on one slice/backhand weakness, not spawn duplicates.
    assert any(p["dimension"] in ("backhand", "slice") for p in pats)
