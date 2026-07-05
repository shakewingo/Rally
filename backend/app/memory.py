"""Tier 2/3 memory: semantic patterns + derived dimension scores.

All strength/score MATH lives here as pure code (no LLM). consolidate.py PROPOSES
ops via Qwen; this module APPLIES them mechanically, so decay is deterministic,
debuggable, and unit-testable with zero mocks. Episodic truth (sessions,
observations) is never touched — patterns and scores are derived views
(PLAN.md §4.1, §9).
"""

import json
import sqlite3

from . import config
from .models import DIMENSIONS


def apply_ops(conn: sqlite3.Connection, ops: dict, session_ids: list[int]) -> dict:
    """Apply consolidation ops mechanically and return the diff counts.

    Order matters: strengthen and new_patterns mark patterns as "touched" so the
    decay pass skips them — a pattern seen this run must not fade this run.

    Args:
        conn: request-scoped SQLite connection.
        ops: validated ops dict (consolidate.parse_ops) with keys new_patterns,
            strengthen, resolve, session_ratings.
        session_ids: sessions consumed this run; recorded as pattern evidence and
            (their max) as the score_history session id.

    Returns:
        dict: {new, reinforced, decayed, faded, resolved} counts.
    """
    touched: set[int] = set()
    reinforced = _strengthen(conn, ops["strengthen"], session_ids, touched)
    new = _insert_new(conn, ops["new_patterns"], session_ids, touched)
    decayed, faded = _decay(conn, touched)
    resolved = _resolve(conn, ops["resolve"])
    _score(conn, ops["session_ratings"], max(session_ids))
    return {"new": new, "reinforced": reinforced, "decayed": decayed,
            "faded": faded, "resolved": resolved}


def _strengthen(conn, ids, session_ids, touched) -> int:
    count = 0
    for pid in ids:
        row = conn.execute("SELECT strength, evidence_json FROM patterns WHERE id=?", (pid,)).fetchone()
        if row is None:
            continue
        strength = row["strength"] + config.STRENGTHEN_BOOST * (1 - row["strength"])
        evidence = _merge_evidence(row["evidence_json"], session_ids)
        conn.execute(
            """UPDATE patterns
               SET strength=?, reinforced_count=reinforced_count+1, evidence_json=?,
                   last_reinforced_at=datetime('now'), status='active'
               WHERE id=?""",
            (strength, json.dumps(evidence), pid),
        )
        touched.add(pid)
        count += 1
    return count


def _insert_new(conn, items, session_ids, touched) -> int:
    count = 0
    evidence = json.dumps(sorted(set(session_ids)))
    for item in items:
        cur = conn.execute(
            """INSERT INTO patterns (statement, dimension, strength, reinforced_count, evidence_json, status)
               VALUES (?, ?, ?, 1, ?, 'active')""",
            (item["statement"], item["dimension"], config.NEW_PATTERN_STRENGTH, evidence),
        )
        touched.add(cur.lastrowid)
        count += 1
    return count


def _decay(conn, touched) -> tuple[int, int]:
    decayed = faded = 0
    for row in conn.execute("SELECT id, strength FROM patterns WHERE status='active'").fetchall():
        if row["id"] in touched:
            continue
        strength = row["strength"] * config.DECAY_FACTOR
        status = "faded" if strength < config.FADE_FLOOR else "active"
        conn.execute("UPDATE patterns SET strength=?, status=? WHERE id=?", (strength, status, row["id"]))
        decayed += 1
        if status == "faded":
            faded += 1
    return decayed, faded


def _resolve(conn, items) -> int:
    count = 0
    for item in items:
        conn.execute("UPDATE patterns SET status='resolved' WHERE id=?", (item["pattern_id"],))
        count += 1
    return count


def _score(conn, ratings, score_session_id) -> None:
    for dimension, rating in ratings.items():
        row = conn.execute("SELECT score FROM dimension_scores WHERE dimension=?", (dimension,)).fetchone()
        if row is None:
            continue  # only the six seeded dimensions are scored
        score = config.EWMA_ALPHA * rating + (1 - config.EWMA_ALPHA) * row["score"]
        conn.execute(
            "UPDATE dimension_scores SET score=?, updated_at=datetime('now') WHERE dimension=?",
            (score, dimension),
        )
        conn.execute(
            "INSERT INTO score_history (session_id, dimension, score) VALUES (?, ?, ?)",
            (score_session_id, dimension, score),
        )


def _merge_evidence(evidence_json, session_ids) -> list[int]:
    try:
        existing = json.loads(evidence_json) if evidence_json else []
    except (json.JSONDecodeError, TypeError):
        existing = []
    return sorted(set(existing) | set(session_ids))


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
        out.append(p)
    return out


def get_scores(conn: sqlite3.Connection) -> dict:
    """Six dimension scores + overall (mean) + current focus."""
    rows = conn.execute("SELECT dimension, score FROM dimension_scores ORDER BY dimension").fetchall()
    dims = [{"dimension": r["dimension"], "score": round(r["score"], 1)} for r in rows]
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
