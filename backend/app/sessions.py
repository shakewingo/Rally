"""Episodic store: session logging and journal reads.

Sessions + observations are append-only truth (PLAN.md §4.1). Ingestion
failure never loses the note: the row stays with status='failed' and zero
observations, ready for a later retry (nanobot raw-fallback pattern).
"""

import datetime as dt
import json
import sqlite3

from . import ingest
from .models import Observation


def week_streak(conn: sqlite3.Connection) -> int:
    """Consecutive ISO weeks with >=1 logged session, counting back from the latest.

    Weeks are keyed by their Monday date so adjacency is a clean 7-day step (robust
    across year boundaries). Uses played_at when present, else the created_at date.
    """
    mondays: set[dt.date] = set()
    for r in conn.execute("SELECT played_at, created_at FROM sessions"):
        raw = r["played_at"] or r["created_at"]
        try:
            d = dt.date.fromisoformat(raw[:10])
        except (ValueError, TypeError):
            continue
        mondays.add(d - dt.timedelta(days=d.weekday()))  # Monday of that week
    if not mondays:
        return 0
    cur, streak = max(mondays), 0
    while cur in mondays:
        streak += 1
        cur -= dt.timedelta(days=7)
    return streak


def _normalize(text: str) -> str:
    """Collapse all runs of whitespace so trivial spacing diffs don't hide a duplicate."""
    return " ".join(text.split())


def find_duplicates(conn: sqlite3.Connection, note: str) -> list[dict]:
    """Existing text sessions whose note is an exact (whitespace-normalized) match of `note`.

    Deliberately exact-only — never similarity — so a genuine repeat of the same
    issue is kept; only an accidental resubmission of identical text is flagged.
    """
    target = _normalize(note)
    return [
        {"id": r["id"], "played_at": r["played_at"], "created_at": r["created_at"]}
        for r in conn.execute(
            "SELECT id, played_at, created_at, raw_note FROM sessions WHERE source='text'"
        )
        if _normalize(r["raw_note"]) == target
    ]


def find_duplicate_media(conn: sqlite3.Connection, url: str) -> list[dict]:
    """Existing video sessions whose media_ref exactly matches url (accidental re-log guard)."""
    return [
        {"id": r["id"], "played_at": r["played_at"], "created_at": r["created_at"]}
        for r in conn.execute(
            "SELECT id, played_at, created_at FROM sessions WHERE source='video' AND media_ref=?",
            (url,),
        )
    ]


def _finalize(conn: sqlite3.Connection, session_id: int, extract_fn) -> None:
    """Run an extractor, store observations, set status; raw-fallback on failure.

    extract_fn() returns (observations, model). Any exception → status='failed',
    error kept, session row preserved (append-only truth — never lose the input).
    """
    try:
        observations, model = extract_fn()
    except Exception as e:
        conn.execute(
            "UPDATE sessions SET status='failed', error=? WHERE id=?", (str(e), session_id)
        )
        return
    _insert_observations(conn, session_id, observations)
    conn.execute(
        "UPDATE sessions SET status='ingested', ingest_model=?, error=NULL WHERE id=?",
        (model, session_id),
    )


def log_session(conn: sqlite3.Connection, note: str, played_at: str | None) -> int:
    """Store a text note, extract, store observations; returns session id."""
    cur = conn.execute(
        "INSERT INTO sessions (played_at, source, raw_note) VALUES (?, 'text', ?)",
        (played_at, note),
    )
    session_id = cur.lastrowid
    _finalize(conn, session_id, lambda: ingest.extract(note))
    return session_id


def log_video_session(conn: sqlite3.Connection, video_url: str, played_at: str | None) -> int:
    """Store a clip reference, extract via Qwen-VL, store observations; returns session id.

    raw_note is '' (the schema requires NOT NULL and a clip has no note); media_ref
    holds the public clip URL, kept even when extraction fails (raw-fallback).
    """
    cur = conn.execute(
        "INSERT INTO sessions (played_at, source, raw_note, media_ref) VALUES (?, 'video', '', ?)",
        (played_at, video_url),
    )
    session_id = cur.lastrowid
    _finalize(conn, session_id, lambda: ingest.extract_video(video_url))
    return session_id


def _insert_observations(
    conn: sqlite3.Connection, session_id: int, observations: list[Observation]
) -> None:
    conn.executemany(
        """INSERT INTO observations
           (session_id, stroke, situation, outcome, error_pattern, confidence, source_ref,
            evidence_type, recurrence_marker, intensity)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                session_id,
                o.stroke,
                o.situation,
                o.outcome,
                o.error_pattern,
                o.confidence,
                o.source_ref,
                o.evidence_type,
                int(o.recurrence_marker),
                o.intensity,
            )
            for o in observations
        ],
    )


def _consolidation_for(conn: sqlite3.Connection, session_id: int) -> dict | None:
    """The diff of the consolidation run that consumed this session (cursor_end), or None.

    Consolidation runs per session in normal use, so the run whose cursor_end equals a
    session's id is the one that turned that session's observations into memory changes.
    """
    row = conn.execute(
        "SELECT ops_json FROM consolidation_runs WHERE cursor_end=? AND status='ok' "
        "ORDER BY id DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    try:
        diff = json.loads(row["ops_json"])
    except (json.JSONDecodeError, TypeError):
        return None
    return diff or None  # a run that stored an empty payload reads as "no change"


def _hydrate(conn: sqlite3.Connection, session: dict) -> dict:
    session["observations"] = [
        dict(o)
        for o in conn.execute(
            "SELECT * FROM observations WHERE session_id=? ORDER BY id", (session["id"],)
        )
    ]
    session["consolidation"] = _consolidation_for(conn, session["id"])
    return session


def get_session(conn: sqlite3.Connection, session_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row is None:
        return None
    return _hydrate(conn, dict(row))


def list_sessions(conn: sqlite3.Connection) -> list[dict]:
    """Journal view: all sessions newest-first, each with observations + its consolidation diff."""
    return [
        _hydrate(conn, dict(row))
        for row in conn.execute("SELECT * FROM sessions ORDER BY id DESC")
    ]
