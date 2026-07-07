"""Tier 2/3 memory: the read/query layer over semantic patterns + dimension scores.

Pure SQL reads shared by the API (`main.py`) and the briefing (`briefing.py`). The WRITE
side — applying consolidation ops (strength math, decay, EWMA) — lives in `consolidate.py`,
next to its only caller. Episodic truth (sessions, observations) is never touched here;
patterns and scores are derived views (PLAN.md §4.1, §9).
"""

import json
import sqlite3

from . import config
from .models import DIMENSIONS


def _pattern_tag(status: str, last_change: str | None, reinforced_count: int) -> str:
    """Scouting-Report lifecycle tag: resolved | faded | fading | reinforced | new.

    'fading' = active but declined in the latest run (last_change), the one label that
    reflects a per-session event rather than a lifetime property. `last_change` is NULL
    on rows never touched by a consolidation run, so fall back to reinforced_count.
    """
    if status == "resolved":
        return "resolved"
    if status == "faded":
        return "faded"
    if last_change == "fading":
        return "fading"
    if last_change == "new":
        return "new"
    if last_change == "reinforced":
        return "reinforced"
    return "reinforced" if reinforced_count > 1 else "new"  # NULL last_change fallback


def list_patterns(conn: sqlite3.Connection, include_faded: bool = False) -> list[dict]:
    """Scouting Report data: active + resolved by default (faded hidden), strength desc."""
    statuses = ("active", "faded", "resolved") if include_faded else ("active", "resolved")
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
               WHERE p.dimension = ds.dimension AND p.status = 'active'
                 AND p.strength >= ?
           )
           ORDER BY ds.score ASC, ds.dimension ASC
           LIMIT 1""",
        (config.FOCUS_MIN_STRENGTH,),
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
