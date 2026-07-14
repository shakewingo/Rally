"""API tests for the video session path. qwen.vl_chat + ingest._head faked; DB real."""

import json
import time

import pytest

from app import ingest, qwen


def _await_ingest(client, session_id, timeout=5.0):
    """Poll /api/sessions until `session_id` leaves 'pending'; returns the session row.

    Video extraction runs in a background daemon thread (the POST returns immediately
    with status='pending'), so tests must wait for the terminal status instead of
    reading it synchronously.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        s = next((s for s in client.get("/api/sessions").json() if s["id"] == session_id), None)
        if s and s["status"] != "pending":
            return s
        time.sleep(0.02)
    raise AssertionError(f"session {session_id} still pending after {timeout}s")

FAKE_VL = json.dumps(
    [{"stroke": "backhand", "situation": "stretched wide", "outcome": "sliced short",
      "error_pattern": "slice sits up under pressure", "confidence": 0.75, "source_ref": "00:05-00:11"}]
)
URL = "https://cdn.example.com/swing.mp4"


@pytest.fixture
def fake_vl_ok(monkeypatch):
    monkeypatch.setattr(qwen, "vl_chat", lambda *a, **kw: FAKE_VL)
    monkeypatch.setattr(ingest, "_head", lambda url: {"content-type": "video/mp4", "content-length": "1048576"})


def test_post_video_session_extracts_and_stores(client, fake_vl_ok):
    resp = client.post("/api/sessions", json={"video_url": URL, "played_at": "2026-07-06"})
    assert resp.status_code == 201
    created = resp.json()
    assert created["source"] == "video"
    assert created["media_ref"] == URL
    assert created["status"] == "pending"  # extraction dispatched to a background thread
    body = _await_ingest(client, created["id"])
    assert body["status"] == "ingested"
    assert len(body["observations"]) == 1
    assert body["observations"][0]["stroke"] == "backhand"


def test_video_session_consolidates_like_text(client, fake_vl_ok):
    client.post("/api/sessions", json={"video_url": URL})
    diff = client.post("/api/consolidate").json()["diff"]
    assert isinstance(diff, dict)  # same memory loop — observations became memory ops
    patterns = client.get("/api/patterns").json()
    assert isinstance(patterns, list)


def test_bad_video_url_returns_422_and_stores_nothing(client, monkeypatch):
    monkeypatch.setattr(ingest, "_head", lambda url: {"content-type": "text/html"})
    resp = client.post("/api/sessions", json={"video_url": URL})
    assert resp.status_code == 422
    assert "not a video" in resp.json()["detail"].lower()
    assert client.get("/api/sessions").json() == []  # no row created


def test_requires_exactly_one_of_note_or_video_url(client):
    assert client.post("/api/sessions", json={}).status_code == 422
    assert client.post("/api/sessions", json={"note": "x", "video_url": URL}).status_code == 422


def test_duplicate_clip_returns_409(client, fake_vl_ok):
    client.post("/api/sessions", json={"video_url": URL})
    resp = client.post("/api/sessions", json={"video_url": URL})
    assert resp.status_code == 409
    assert len(client.get("/api/sessions").json()) == 1
    forced = client.post("/api/sessions", json={"video_url": URL, "force": True})
    assert forced.status_code == 201
