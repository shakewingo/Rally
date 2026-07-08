"""Tier 2/3 read facade: queries over semantic patterns + dimension scores.

`Memory` wraps a request-scoped connection and answers "what does Rally know" — the
read side shared by the API (`main.py`), the briefing, and the dashboard. The WRITE
side (consolidation strength math, decay, EWMA) lives in `consolidate.py`. Episodic
truth is never touched here; patterns and scores are derived views (PLAN.md §4.1, §9).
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


class Memory:
    """Read/query layer over Tier 2 (patterns) and Tier 3 (scores/focus)."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def list_patterns(self, include_faded: bool = False) -> list[dict]:
        """Scouting Report data: active/resolving/resolved by default (faded hidden), strength desc."""
        statuses = (LIFECYCLE_STATUSES if include_faded
                    else (Status.ACTIVE, Status.RESOLVING, Status.RESOLVED))
        placeholders = ",".join("?" for _ in statuses)
        rows = self.conn.execute(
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

    def get_scores(self) -> dict:
        """Six dimension scores (each with its delta vs last session) + overall + current focus."""
        rows = self.conn.execute(
            "SELECT dimension, score FROM dimension_scores ORDER BY dimension"
        ).fetchall()
        deltas = self.recent_score_deltas()
        dims = [
            {"dimension": r["dimension"], "score": round(r["score"], 1),
             "delta": deltas.get(r["dimension"], 0.0)}
            for r in rows
        ]
        overall = round(sum(d["score"] for d in dims) / len(dims), 1) if dims else 0.0
        return {"dimensions": dims, "overall": overall, "focus": self.current_focus()}

    def current_focus(self) -> str | None:
        """Lowest-scoring dimension that has an active pattern ≥ FOCUS_MIN_STRENGTH."""
        row = self.conn.execute(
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

    def recent_score_deltas(self) -> dict[str, float]:
        """Per-dimension latest-minus-previous score from score_history (0.0 if <2 points)."""
        out: dict[str, float] = {}
        for dim in DIMENSIONS:
            rows = self.conn.execute(
                "SELECT score FROM score_history WHERE dimension=? ORDER BY id DESC LIMIT 2", (dim,)
            ).fetchall()
            out[dim] = round(rows[0]["score"] - rows[1]["score"], 1) if len(rows) >= 2 else 0.0
        return out

    def list_concepts(self) -> list[dict]:
        """The emergent mechanism tree: framework concepts, each with its member patterns.

        Concepts are the framework-axis nodes (§6); members are the patterns clustered
        into them. Ordered by framework then strength so the Scout Report renders a stable
        framework ▸ concept ▸ pattern tree.
        """
        out = []
        for c in self.conn.execute(
            "SELECT id, label, framework, strength, valence_state, status, last_change "
            "FROM concepts ORDER BY framework, strength DESC, id"
        ).fetchall():
            concept = dict(c)
            concept["strength"] = round(concept["strength"], 2)
            concept["members"] = [
                {"id": p["id"], "statement": p["statement"], "dimension": p["dimension"],
                 "strength": round(p["strength"], 2), "status": p["status"]}
                for p in self.conn.execute(
                    "SELECT id, statement, dimension, strength, status FROM patterns "
                    "WHERE concept_id=? ORDER BY strength DESC, id", (concept["id"],)
                )
            ]
            out.append(concept)
        return out

    def briefing_context(self) -> dict:
        """The bounded memory packet the briefing reasons over (no raw notes) — §4.1.

        Assembled, not dumped: top active patterns by strength + resolved wins + all six
        scores with deltas + current focus. ~1-2k tokens regardless of history length.
        """
        patterns = self.list_patterns()  # active + resolving + resolved, strength desc
        active = [p for p in patterns if p["status"] == Status.ACTIVE][: config.BRIEFING_TOP_PATTERNS]
        resolved = [p for p in patterns if p["status"] == Status.RESOLVED]
        scores = self.get_scores()
        deltas = self.recent_score_deltas()
        return {
            "focus": scores["focus"],
            "overall": scores["overall"],
            "patterns": [
                {"statement": p["statement"], "dimension": p["dimension"],
                 "seen": p["seen"], "strength": round(p["strength"], 2)}
                for p in active
            ],
            "resolved": [
                {"statement": p["statement"], "dimension": p["dimension"]} for p in resolved
            ],
            "scores": [
                {"dimension": d["dimension"], "score": d["score"],
                 "delta": deltas.get(d["dimension"], 0.0)}
                for d in scores["dimensions"]
            ],
        }
