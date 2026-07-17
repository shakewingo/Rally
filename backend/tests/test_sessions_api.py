"""API tests for session logging + journal. Qwen is faked at the qwen.chat seam;
DB and app stack are real.
"""

import json

import pytest

from app import qwen
from app.sessions import EpisodicStore

FAKE_EXTRACTION = json.dumps(
    [
        {
            "stroke": "backhand",
            "situation": "pushed deep",
            "outcome": "slice sails long",
            "error_pattern": "slice floats long under depth pressure",
            "confidence": 0.8,
            "source_ref": "slice kept sailing long",
        },
        {
            "stroke": "serve",
            "situation": None,
            "outcome": "strong day, ~6 aces",
            "error_pattern": None,
            "confidence": 0.9,
            "source_ref": "Serve felt great",
        },
    ]
)

NOTE = (
    "Played 2h with Alex. Backhand slice kept sailing long whenever he pushed me deep. "
    "Serve felt great - maybe 6 aces."
)


@pytest.fixture
def fake_qwen_ok(monkeypatch):
    monkeypatch.setattr(qwen, "chat", lambda *a, **kw: FAKE_EXTRACTION)


@pytest.fixture
def fake_qwen_down(monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("qwen unavailable")

    monkeypatch.setattr(qwen, "chat", boom)


def test_post_session_stores_note_and_observations(client, fake_qwen_ok):
    resp = client.post("/api/sessions", json={"note": NOTE, "played_at": "2026-07-04"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "ingested"
    assert body["raw_note"] == NOTE
    assert body["played_at"] == "2026-07-04"
    assert body["ingest_model"]
    assert len(body["observations"]) == 2
    assert body["observations"][0]["stroke"] == "backhand"
    assert body["observations"][1]["confidence"] == 0.9


def test_post_session_persists_across_requests(client, fake_qwen_ok):
    session_id = client.post("/api/sessions", json={"note": NOTE}).json()["id"]
    listed = client.get("/api/sessions").json()
    assert [s["id"] for s in listed] == [session_id]
    assert len(listed[0]["observations"]) == 2


def test_extraction_failure_keeps_raw_note(client, fake_qwen_down):
    resp = client.post("/api/sessions", json={"note": NOTE})
    assert resp.status_code == 201  # user input is never lost to a model error
    body = resp.json()
    assert body["status"] == "failed"
    assert body["raw_note"] == NOTE
    assert body["observations"] == []
    assert "qwen unavailable" in body["error"]


def test_unparseable_extraction_keeps_raw_note(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", lambda *a, **kw: "no json here, sorry")
    body = client.post("/api/sessions", json={"note": NOTE}).json()
    assert body["status"] == "failed"
    assert body["observations"] == []


def test_empty_note_rejected(client, fake_qwen_ok):
    assert client.post("/api/sessions", json={"note": ""}).status_code == 422
    assert client.post("/api/sessions", json={"note": "   "}).status_code == 422


def test_journal_lists_newest_first(client, fake_qwen_ok):
    first = client.post("/api/sessions", json={"note": "session one " + NOTE}).json()["id"]
    second = client.post("/api/sessions", json={"note": "session two " + NOTE}).json()["id"]
    listed = client.get("/api/sessions").json()
    assert [s["id"] for s in listed] == [second, first]


def test_extractor_receives_the_note(client, monkeypatch):
    seen = {}

    def capture(prompt, **kw):
        seen["prompt"] = prompt
        return FAKE_EXTRACTION

    monkeypatch.setattr(qwen, "chat", capture)
    client.post("/api/sessions", json={"note": NOTE})
    assert NOTE in seen["prompt"]


def test_duplicate_note_returns_409_and_stores_nothing(client, fake_qwen_ok):
    client.post("/api/sessions", json={"note": NOTE, "played_at": "2026-07-05"})
    resp = client.post("/api/sessions", json={"note": NOTE})
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert len(detail["duplicates"]) == 1
    assert detail["duplicates"][0]["played_at"] == "2026-07-05"
    assert len(client.get("/api/sessions").json()) == 1  # the duplicate was not stored


def test_force_inserts_duplicate(client, fake_qwen_ok):
    client.post("/api/sessions", json={"note": NOTE})
    resp = client.post("/api/sessions", json={"note": NOTE, "force": True})
    assert resp.status_code == 201
    assert len(client.get("/api/sessions").json()) == 2


def test_duplicate_detection_normalizes_whitespace(client, fake_qwen_ok):
    client.post("/api/sessions", json={"note": NOTE})
    padded = "   " + NOTE.replace(" ", "   ") + "  "  # same words, different spacing
    assert client.post("/api/sessions", json={"note": padded}).status_code == 409


def test_different_note_is_not_flagged(client, fake_qwen_ok):
    client.post("/api/sessions", json={"note": NOTE})
    resp = client.post("/api/sessions", json={"note": "Totally different note about my forehand."})
    assert resp.status_code == 201


def test_week_streak_counts_consecutive_weeks(client):
    from app import config, db

    db.init_db(config.DEV_USER_ID)  # no request has been made yet to trigger lazy init
    conn = db.connect(config.DEV_USER_ID)
    for d in ["2026-07-01", "2026-06-24", "2026-06-17"]:  # three consecutive weeks (7 days apart)
        conn.execute("INSERT INTO sessions (raw_note, played_at, status) VALUES ('n', ?, 'ingested')", (d,))
    conn.commit()
    assert EpisodicStore(conn).week_streak() == 3
    # an isolated session weeks earlier does not extend the current streak
    conn.execute("INSERT INTO sessions (raw_note, played_at, status) VALUES ('n', '2026-05-27', 'ingested')")
    conn.commit()
    assert EpisodicStore(conn).week_streak() == 3
    conn.close()


def test_week_streak_zero_when_empty(client):
    from app import config, db

    db.init_db(config.DEV_USER_ID)  # no request has been made yet to trigger lazy init
    conn = db.connect(config.DEV_USER_ID)
    assert EpisodicStore(conn).week_streak() == 0
    conn.close()


def test_scores_endpoint_includes_streak(client, fake_qwen_ok):
    client.post("/api/sessions", json={"note": NOTE, "played_at": "2026-07-01"})
    scores = client.get("/api/scores").json()
    assert scores["streak"] == 1
    assert len(scores["dimensions"]) == 6


def test_delete_session_preserves_remaining_patterns(client, monkeypatch):
    """Deleting one session: orphaned patterns removed, scores reversed, non-orphaned patterns kept."""
    # --- helpers: fake extraction + consolidation ---
    def _fake_extract(prompt, *, system=None, model=None, thinking=False):
        return json.dumps([{
            "stroke": "backhand", "situation": "pushed deep", "outcome": "slice sails long",
            "error_pattern": "slice floats long", "confidence": 0.8,
            "source_ref": "slice", "evidence_type": "issue",
        }])

    def _fake_cons_new(prompt, *, system=None, model=None, thinking=False):
        # Session 1's obs gets id 1
        return json.dumps({
            "matches": [],
            "new_patterns": [{"statement": "BH slice floats", "dimension": "backhand",
                              "observation_ids": [1]}],
            "session_ratings": {"backhand": 40},
        })

    def _fake_cons_new2(prompt, *, system=None, model=None, thinking=False):
        # Session 2's obs gets id 2
        return json.dumps({
            "matches": [],
            "new_patterns": [{"statement": "Serve toss inconsistent", "dimension": "serve",
                              "observation_ids": [2]}],
            "session_ratings": {"serve": 55},
        })

    alpha = 0.35  # EWMA_ALPHA

    # Session 1: backhand issue
    monkeypatch.setattr(qwen, "chat", _fake_extract)
    s1 = client.post("/api/sessions", json={"note": "backhand slice long"}).json()
    monkeypatch.setattr(qwen, "chat", _fake_cons_new)
    c1 = client.post("/api/consolidate").json()
    assert c1["status"] == "ok"
    assert c1["diff"]["new"] == 1

    # Session 2: serve issue
    monkeypatch.setattr(qwen, "chat", _fake_extract)
    s2 = client.post("/api/sessions", json={"note": "serve toss inconsistent"}).json()
    monkeypatch.setattr(qwen, "chat", _fake_cons_new2)
    c2 = client.post("/api/consolidate").json()
    assert c2["status"] == "ok"
    assert c2["diff"]["new"] == 1

    # Verify 2 patterns exist
    patterns = client.get("/api/patterns").json()
    assert len(patterns) == 2

    # Record scores before deletion
    scores_before = client.get("/api/scores").json()
    bh_before = next(d["score"] for d in scores_before["dimensions"] if d["dimension"] == "backhand")
    serve_before = next(d["score"] for d in scores_before["dimensions"] if d["dimension"] == "serve")

    # Delete session 1
    resp = client.delete(f"/api/sessions/{s1['id']}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["deleted_session_id"] == s1["id"]

    # Session 2 still exists
    sessions = client.get("/api/sessions").json()
    assert len(sessions) == 1
    assert sessions[0]["id"] == s2["id"]

    # Backhand pattern is orphaned (empty evidence, reinforced_count=1) → deleted.
    # Serve pattern survives (still has evidence from session 2).
    patterns = client.get("/api/patterns").json()
    assert len(patterns) == 1, f"Expected 1 pattern after delete, got {len(patterns)}"
    assert patterns[0]["dimension"] == "serve", \
        "Serve pattern should survive; backhand pattern should be removed as orphaned"

    # Scores: backhand should revert to baseline 50 (its only session was deleted).
    scores_after = client.get("/api/scores").json()
    bh_after = next(d["score"] for d in scores_after["dimensions"] if d["dimension"] == "backhand")
    assert bh_after == 50.0, \
        f"Backhand score should revert to 50 after deleting its only session, got {bh_after}"

    # Serve score should be unchanged (session 2 still exists).
    serve_after = next(d["score"] for d in scores_after["dimensions"] if d["dimension"] == "serve")
    assert serve_after == serve_before, \
        f"Serve score should be unchanged, was {serve_before}, got {serve_after}"


def test_delete_latest_session_cleans_orphaned_patterns(client, monkeypatch):
    """Deleting the latest session removes patterns/concepts it introduced."""
    def _fake_extract(prompt, *, system=None, model=None, thinking=False):
        return json.dumps([{
            "stroke": "backhand", "situation": "pushed deep", "outcome": "slice sails long",
            "error_pattern": "slice floats long", "confidence": 0.8,
            "source_ref": "slice", "evidence_type": "issue",
        }])

    def _fake_cons_new(prompt, *, system=None, model=None, thinking=False):
        return json.dumps({
            "matches": [],
            "new_patterns": [{"statement": "BH slice floats", "dimension": "backhand",
                              "observation_ids": [1]}],
            "session_ratings": {"backhand": 40},
        })

    def _fake_cons_new2(prompt, *, system=None, model=None, thinking=False):
        return json.dumps({
            "matches": [],
            "new_patterns": [{"statement": "Serve toss inconsistent", "dimension": "serve",
                              "observation_ids": [2]}],
            "session_ratings": {"serve": 55},
        })

    # Session 1: backhand issue
    monkeypatch.setattr(qwen, "chat", _fake_extract)
    s1 = client.post("/api/sessions", json={"note": "backhand slice long"}).json()
    monkeypatch.setattr(qwen, "chat", _fake_cons_new)
    c1 = client.post("/api/consolidate").json()
    assert c1["status"] == "ok"
    assert c1["diff"]["new"] == 1

    # Session 2: serve issue (latest)
    monkeypatch.setattr(qwen, "chat", _fake_extract)
    s2 = client.post("/api/sessions", json={"note": "serve toss inconsistent"}).json()
    monkeypatch.setattr(qwen, "chat", _fake_cons_new2)
    c2 = client.post("/api/consolidate").json()
    assert c2["status"] == "ok"
    assert c2["diff"]["new"] == 1

    assert len(client.get("/api/patterns").json()) == 2

    # Delete session 2 (latest) — its serve pattern should be removed.
    resp = client.delete(f"/api/sessions/{s2['id']}")
    assert resp.status_code == 200

    patterns = client.get("/api/patterns").json()
    assert len(patterns) == 1, f"Expected 1 pattern after deleting latest, got {len(patterns)}"
    assert patterns[0]["dimension"] == "backhand", \
        "Only backhand pattern (from session 1) should survive"

    # Delete session 1 (now latest) — its pattern is also orphaned.
    resp = client.delete(f"/api/sessions/{s1['id']}")
    assert resp.status_code == 200

    patterns = client.get("/api/patterns").json()
    assert len(patterns) == 0, \
        "Backhand pattern removed because session 1 is now the latest and its pattern is orphaned"


def test_delete_nonexistent_session_returns_404(client):
    assert client.delete("/api/sessions/9999").status_code == 404


@pytest.mark.live
def test_live_extraction_end_to_end(client):
    """Real Qwen call: a realistic note produces at least one grounded observation."""
    resp = client.post("/api/sessions", json={"note": NOTE})
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "ingested"
    strokes = {o["stroke"] for o in body["observations"]}
    assert "backhand" in strokes or "serve" in strokes
    # Valence is classified (§3): the note has a fault ("slice sailing long") and a
    # positive ("serve felt great") — at least one observation must be non-neutral.
    types = {o["evidence_type"] for o in body["observations"]}
    assert types & {"issue", "improvement", "reminder"}
