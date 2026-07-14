"""Briefing via the API. Fakes swap at the qwen.chat seam."""

import json

import pytest

from app import qwen


def _fake_obs(prompt, *, system=None, model=None, thinking=False):
    return json.dumps([{"stroke": "backhand", "outcome": "slice long",
                        "error_pattern": "slice floats long", "confidence": 0.8, "source_ref": "x",
                        "evidence_type": "issue"}])


def _fake_ops(prompt, *, system=None, model=None, thinking=False):
    return json.dumps({"new_patterns": [{"statement": "Backhand slice floats long", "dimension": "backhand"}],
                       "strengthen": [], "resolve": [], "session_ratings": {"backhand": 40}})


def _fake_brief(prompt, *, system=None, model=None, thinking=False):
    return "Focus on your backhand slice; take it earlier. Lean on your serve."


def test_post_and_get_briefing(client, monkeypatch):
    # build a little memory first
    monkeypatch.setattr(qwen, "chat", _fake_obs)
    client.post("/api/sessions", json={"note": "backhand slice long"})
    monkeypatch.setattr(qwen, "chat", _fake_ops)
    client.post("/api/consolidate")

    monkeypatch.setattr(qwen, "chat", _fake_brief)
    posted = client.post("/api/briefing").json()
    assert posted["content"].startswith("Focus on your backhand")
    assert posted["grounded_in"]["patterns"]["active"][0]["statement"] == "Backhand slice floats long"

    got = client.get("/api/briefing").json()
    assert got["briefing_id"] == posted["briefing_id"]
    assert "grounded_in" in got


def test_get_briefing_null_when_none(client):
    assert client.get("/api/briefing").json() is None


def test_briefing_on_thin_memory(client, monkeypatch):
    # no sessions, no patterns, all scores 50 -> still returns a briefing
    monkeypatch.setattr(qwen, "chat", _fake_brief)
    body = client.post("/api/briefing").json()
    assert body["content"]
    assert body["grounded_in"]["focus"]["framework"] is None   # no concepts → no framework focus
    assert body["grounded_in"]["focus"]["stroke"] is not None      # stroke focus always present
    assert len(body["grounded_in"]["scores"]) == 6


@pytest.mark.live
def test_live_briefing_mentions_reinforced_dimension(client):
    for note in ["Backhand slice sailed long under pressure.", "Backhand slice floated long again."]:
        client.post("/api/sessions", json={"note": note})
        client.post("/api/consolidate")
    body = client.post("/api/briefing").json()
    assert "backhand" in body["content"].lower()
