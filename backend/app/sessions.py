"""Episodic store: session logging and journal reads.

Sessions + observations are append-only truth (PLAN.md §4.1). Ingestion
failure never loses the note: the row stays with status='failed' and zero
observations, ready for a later retry (nanobot raw-fallback pattern).
"""

import sqlite3

from . import ingest
from .models import Observation


def log_session(conn: sqlite3.Connection, note: str, played_at: str | None) -> int:
    """Store the note, run extraction, store observations; returns session id."""
    cur = conn.execute(
        "INSERT INTO sessions (played_at, source, raw_note) VALUES (?, 'text', ?)",
        (played_at, note),
    )
    session_id = cur.lastrowid
    try:
        observations, model = ingest.extract(note)
    except Exception as e:
        conn.execute(
            "UPDATE sessions SET status='failed', error=? WHERE id=?",
            (str(e), session_id),
        )
        return session_id
    _insert_observations(conn, session_id, observations)
    conn.execute(
        "UPDATE sessions SET status='ingested', ingest_model=?, error=NULL WHERE id=?",
        (model, session_id),
    )
    return session_id


def _insert_observations(
    conn: sqlite3.Connection, session_id: int, observations: list[Observation]
) -> None:
    conn.executemany(
        """INSERT INTO observations
           (session_id, stroke, situation, outcome, error_pattern, confidence, source_ref)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                session_id,
                o.stroke,
                o.situation,
                o.outcome,
                o.error_pattern,
                o.confidence,
                o.source_ref,
            )
            for o in observations
        ],
    )


def get_session(conn: sqlite3.Connection, session_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row is None:
        return None
    session = dict(row)
    session["observations"] = [
        dict(o)
        for o in conn.execute(
            "SELECT * FROM observations WHERE session_id=? ORDER BY id", (session_id,)
        )
    ]
    return session


def list_sessions(conn: sqlite3.Connection) -> list[dict]:
    """Journal view: all sessions newest-first, each with its observations."""
    sessions = [dict(row) for row in conn.execute("SELECT * FROM sessions ORDER BY id DESC")]
    for session in sessions:
        session["observations"] = [
            dict(o)
            for o in conn.execute(
                "SELECT * FROM observations WHERE session_id=? ORDER BY id",
                (session["id"],),
            )
        ]
    return sessions
