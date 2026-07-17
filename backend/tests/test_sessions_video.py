"""log_video_session + dup scoping. extract_video faked; real SQLite."""

import json
import time

import pytest

from app import db, ingest
from app.sessions import EpisodicStore

FAKE_VL = json.dumps([{"stroke": "serve", "outcome": "flat, wide", "confidence": 0.8, "source_ref": "00:01-00:04"}])
URL = "https://cdn.example.com/swing.mp4"


def _await_status(conn, session_id, timeout=5.0):
    """Poll the session row until it leaves 'pending'; returns the hydrated session.

    Extraction runs in a background daemon thread with its own connection, so the
    terminal status ('ingested'/'failed') appears only after that thread commits.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = EpisodicStore(conn).get_session(session_id)
        if row["status"] != "pending":
            return row
        time.sleep(0.02)
    raise AssertionError(f"session {session_id} still pending after {timeout}s")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init_db(config.DEV_USER_ID)
    c = db.connect(config.DEV_USER_ID)
    yield c
    c.close()


def test_log_video_session_ingests(conn, monkeypatch):
    monkeypatch.setattr(ingest, "extract_video", lambda url: (ingest.parse_observations(FAKE_VL), "qwen3-vl-plus"))
    sid = EpisodicStore(conn).log_video_session(URL, "2026-07-06")
    row = _await_status(conn, sid)  # extraction finishes in a background thread
    assert row["source"] == "video"
    assert row["media_ref"] == URL
    assert row["raw_note"] == ""
    assert row["status"] == "ingested"
    assert row["ingest_model"] == "qwen3-vl-plus"
    assert len(row["observations"]) == 1
    assert row["observations"][0]["stroke"] == "serve"


def test_log_video_session_raw_fallback_on_failure(conn, monkeypatch):
    def boom(url):
        raise RuntimeError("VL unreachable")

    monkeypatch.setattr(ingest, "extract_video", boom)
    sid = EpisodicStore(conn).log_video_session(URL, None)
    row = _await_status(conn, sid)
    assert row["status"] == "failed"
    assert row["media_ref"] == URL  # clip link kept for retry
    assert row["observations"] == []
    assert "VL unreachable" in row["error"]


def test_find_duplicates_ignores_video_rows(conn, monkeypatch):
    # Two video sessions both have raw_note='' — they must NOT be flagged as text duplicates.
    monkeypatch.setattr(ingest, "extract_video", lambda url: ([], "qwen3-vl-plus"))
    EpisodicStore(conn).log_video_session(URL, None)
    EpisodicStore(conn).log_video_session("https://cdn.example.com/other.mp4", None)
    assert EpisodicStore(conn).find_duplicates("") == []


def test_find_duplicate_media_matches_same_url(conn, monkeypatch):
    monkeypatch.setattr(ingest, "extract_video", lambda url: ([], "qwen3-vl-plus"))
    EpisodicStore(conn).log_video_session(URL, "2026-07-06")
    dups = EpisodicStore(conn).find_duplicate_media(URL)
    assert len(dups) == 1
    assert dups[0]["played_at"] == "2026-07-06"
    assert EpisodicStore(conn).find_duplicate_media("https://cdn.example.com/nope.mp4") == []
