"""Tier 2/3 memory: the read/query layer over semantic patterns + dimension scores.

Pure SQL reads shared by the API (`main.py`) and the briefing (`briefing.py`). The WRITE
side — applying consolidation ops (strength math, decay, EWMA) — lives in `consolidate.py`,
next to its only caller. Episodic truth (sessions, observations) is never touched here;
patterns and scores are derived views (PLAN.md §4.1, §9).
"""

import json
import sqlite3

from . import config
from .models import DIMENSIONS, LIFECYCLE_STATUSES, Change, Status


def _pattern_tag(status: str, last_change: str | None, reinforced_count: int) -> str:
    """Scouting-Report lifecycle tag (§5). Terminal states win over per-run events;
    among active/resolving rows the latest run's event (last_change) is the label.

    `last_change` is NULL on rows never touched by a run, so fall back to
    reinforced_count. 'relapsed'/'reactivated' render on an active pattern that just
    reopened; 'resolving' is shown when the latest run moved it forward ('improving').
    """
    if status == Status.RESOLVED:
        return Status.RESOLVED
    if status == Status.FADED:
        return Status.FADED
    if status == Status.RESOLVING:
        return Status.RESOLVING
    if last_change in (Change.RELAPSED, Change.REACTIVATED, Change.FADING, Change.NEW, Change.REINFORCED):
        return last_change
    return Change.REINFORCED if reinforced_count > 1 else Change.NEW  # NULL last_change fallback


def list_patterns(conn: sqlite3.Connection, include_faded: bool = False) -> list[dict]:
    """Scouting Report data: active/resolving/resolved by default (faded hidden), strength desc."""
    statuses = (LIFECYCLE_STATUSES if include_faded
                else (Status.ACTIVE, Status.RESOLVING, Status.RESOLVED))
    placeholders = ",".join("?" for _ in statuses)
    rows = conn.execute(
        f"SELECT * FROM patterns WHERE status IN ({placeholders}) ORDER BY strength DESC, id DESC",
        statuses,
    ).fetchall()
    out = []
    for r in rows:
        p = dict(r)
        try:
            evidence = json.loads(p.get("evidence_json") or "[]")
        except (json.JSONDecodeError, TypeError):
            evidence = []
        p["evidence"] = evidence
        p["seen"] = len(evidence)
        p["tag"] = _pattern_tag(p["status"], p.get("last_change"), p["reinforced_count"])
        out.append(p)
    return out


def get_scores(conn: sqlite3.Connection) -> dict:
    """Six dimension scores (each with its delta vs last session) + overall + current focus."""
    rows = conn.execute("SELECT dimension, score FROM dimension_scores ORDER BY dimension").fetchall()
    deltas = recent_score_deltas(conn)
    dims = [
        {"dimension": r["dimension"], "score": round(r["score"], 1),
         "delta": deltas.get(r["dimension"], 0.0)}
        for r in rows
    ]
    overall = round(sum(d["score"] for d in dims) / len(dims), 1) if dims else 0.0
    return {"dimensions": dims, "overall": overall, "focus": current_focus(conn)}


def current_focus(conn: sqlite3.Connection) -> str | None:
    """Lowest-scoring dimension that has an active pattern ≥ FOCUS_MIN_STRENGTH."""
    row = conn.execute(
        """SELECT ds.dimension AS dimension
           FROM dimension_scores ds
           WHERE EXISTS (
               SELECT 1 FROM patterns p
               WHERE p.dimension = ds.dimension AND p.status = ?
                 AND p.strength >= ?
           )
           ORDER BY ds.score ASC, ds.dimension ASC
           LIMIT 1""",
        (Status.ACTIVE, config.FOCUS_MIN_STRENGTH),
    ).fetchone()
    return row["dimension"] if row else None


def recent_score_deltas(conn: sqlite3.Connection) -> dict[str, float]:
    """Per-dimension latest-minus-previous score from score_history (0.0 if <2 points)."""
    out: dict[str, float] = {}
    for dim in DIMENSIONS:
        rows = conn.execute(
            "SELECT score FROM score_history WHERE dimension=? ORDER BY id DESC LIMIT 2", (dim,)
        ).fetchall()
        out[dim] = round(rows[0]["score"] - rows[1]["score"], 1) if len(rows) >= 2 else 0.0
    return out
