"""Episodic store (Tier 1 truth): session logging + journal reads.

`EpisodicStore` wraps a request-scoped connection. Sessions + observations are
append-only truth (PLAN.md §4.1): ingestion failure never loses the note — the row
stays with status='failed' and zero observations, ready for a later retry (nanobot
raw-fallback). Semantic patterns/scores are derived elsewhere and never mutate this tier.
"""

import datetime as dt
import json
import sqlite3

from . import ingest
from .models import Observation


def _normalize(text: str) -> str:
    """Collapse all runs of whitespace so trivial spacing diffs don't hide a duplicate."""
    return " ".join(text.split())


class EpisodicStore:
    """Session/observation writes and journal reads over one request-scoped connection."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ── writes ────────────────────────────────────────────────────────────────
    def log_session(self, note: str, played_at: str | None) -> int:
        """Store a text note, extract, store observations; returns session id."""
        cur = self.conn.execute(
            "INSERT INTO sessions (played_at, source, raw_note) VALUES (?, 'text', ?)",
            (played_at, note),
        )
        session_id = cur.lastrowid
        self._finalize(session_id, lambda: ingest.extract(note))
        return session_id

    def log_video_session(self, video_url: str, played_at: str | None) -> int:
        """Store a clip reference, extract via Qwen-VL, store observations; returns id.

        raw_note is '' (schema NOT NULL, a clip has no note); media_ref holds the
        public URL, kept even when extraction fails (raw-fallback).
        """
        cur = self.conn.execute(
            "INSERT INTO sessions (played_at, source, raw_note, media_ref) VALUES (?, 'video', '', ?)",
            (played_at, video_url),
        )
        session_id = cur.lastrowid
        self._finalize(session_id, lambda: ingest.extract_video(video_url))
        return session_id

    def log_session_manual(
        self, *, source: str, observations: list[Observation], model: str,
        played_at: str | None = None, raw_note: str = "", media_ref: str | None = None,
    ) -> int:
        """Store a session with pre-extracted observations (no model call).

        For polish/replay loops where extraction is done externally — avoids a
        second model call and lets the caller control the model used.
        """
        cur = self.conn.execute(
            "INSERT INTO sessions (played_at, source, raw_note, media_ref) VALUES (?, ?, ?, ?)",
            (played_at, source, raw_note, media_ref),
        )
        session_id = cur.lastrowid
        self._insert_observations(session_id, observations)
        self.conn.execute(
            "UPDATE sessions SET status='ingested', ingest_model=?, error=NULL WHERE id=?",
            (model, session_id),
        )
        return session_id

    def _finalize(self, session_id: int, extract_fn) -> None:
        """Run an extractor, store observations, set status; raw-fallback on failure."""
        try:
            observations, model = extract_fn()
        except Exception as e:
            self.conn.execute(
                "UPDATE sessions SET status='failed', error=? WHERE id=?", (str(e), session_id)
            )
            return
        self._insert_observations(session_id, observations)
        self.conn.execute(
            "UPDATE sessions SET status='ingested', ingest_model=?, error=NULL WHERE id=?",
            (model, session_id),
        )

    def _insert_observations(self, session_id: int, observations: list[Observation]) -> None:
        self.conn.executemany(
            """INSERT INTO observations
               (session_id, stroke, situation, outcome, error_pattern, confidence, source_ref,
                evidence_type, recurrence_marker, intensity)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (session_id, o.stroke, o.situation, o.outcome, o.error_pattern,
                 o.confidence, o.source_ref, o.evidence_type, int(o.recurrence_marker), o.intensity)
                for o in observations
            ],
        )

    # ── dedupe guards (exact-only; a genuine repeat of an issue is kept) ─────────
    def find_duplicates(self, note: str) -> list[dict]:
        """Existing text sessions whose note exactly (whitespace-normalized) matches `note`."""
        target = _normalize(note)
        return [
            {"id": r["id"], "played_at": r["played_at"], "created_at": r["created_at"]}
            for r in self.conn.execute(
                "SELECT id, played_at, created_at, raw_note FROM sessions WHERE source='text'"
            )
            if _normalize(r["raw_note"]) == target
        ]

    def find_duplicate_media(self, url: str) -> list[dict]:
        """Existing video sessions whose media_ref exactly matches url (re-log guard)."""
        return [
            {"id": r["id"], "played_at": r["played_at"], "created_at": r["created_at"]}
            for r in self.conn.execute(
                "SELECT id, played_at, created_at FROM sessions WHERE source='video' AND media_ref=?",
                (url,),
            )
        ]

    # ── journal reads ───────────────────────────────────────────────────────────
    def get_session(self, session_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            return None
        return self._hydrate(dict(row))

    def list_sessions(self) -> list[dict]:
        """Journal view: all sessions newest-first, each with observations + its consolidation diff."""
        return [
            self._hydrate(dict(row))
            for row in self.conn.execute("SELECT * FROM sessions ORDER BY id DESC")
        ]

    def _hydrate(self, session: dict) -> dict:
        session["observations"] = [
            dict(o)
            for o in self.conn.execute(
                "SELECT * FROM observations WHERE session_id=? ORDER BY id", (session["id"],)
            )
        ]
        session["consolidation"] = self._consolidation_for(session["id"])
        return session

    def _consolidation_for(self, session_id: int) -> dict | None:
        """The diff of the consolidation run that consumed this session (cursor_end), or None."""
        row = self.conn.execute(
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

    # ── derived-from-episodes ────────────────────────────────────────────────────
    def week_streak(self) -> int:
        """Consecutive ISO weeks with >=1 logged session, counting back from the latest.

        Weeks are keyed by their Monday date so adjacency is a clean 7-day step
        (robust across year boundaries). Uses played_at when present, else created_at.
        """
        mondays: set[dt.date] = set()
        for r in self.conn.execute("SELECT played_at, created_at FROM sessions"):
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
