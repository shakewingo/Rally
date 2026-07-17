"""MemoryAgent: the composition root that ties the memory-core tiers together.

One request-scoped facade that owns the episodic store (Tier 1 truth), the
consolidator (reflection / write), and all Tier 2/3 read queries — plus the
pre-session briefing, which reasons (one Qwen call) over the bounded memory
packet. `main.py` depends on this single object, so endpoints read as
`agent.list_patterns()`, `agent.consolidator.run()`, `agent.episodes.log_session(...)`.
"""

import json
import sqlite3

from fastapi import HTTPException

from . import config, qwen
from .consolidate import Consolidator
from .models import DIMENSIONS, FRAMEWORKS, LIFECYCLE_STATUSES, Change, Status
from .sessions import EpisodicStore


# ── Module-level helpers ──────────────────────────────────────────────────────

def _concept_valence(members: list[dict]) -> str:
    """A concept's valence from its members' lifecycle: relapsed → regressed;
    any active → weakness; any resolving → improving; else consolidated."""
    if any(m.get("last_change") == Change.RELAPSED for m in members):
        return "regressed"
    statuses = {m["status"] for m in members}
    if Status.ACTIVE in statuses:
        return "weakness"
    if Status.RESOLVING in statuses:
        return "improving"
    return "consolidated"


def _framework_band(concepts: list[dict]) -> str:
    """A framework's band from its concepts' valence: regressed > weakness > improving > consolidated."""
    valences = {c["valence_state"] for c in concepts}
    for band in ("regressed", "weakness", "improving"):
        if band in valences:
            return band
    return "consolidated"


def _pick_focus_framework(frameworks: list[dict]) -> dict | None:
    """Lowest-health framework with a live weakness/regressed band, else None."""
    live = [f for f in frameworks if f["band"] in ("weakness", "regressed")]
    return min(live, key=lambda f: f["health"]) if live else None


def _pattern_tag(status: str, last_change: str | None, reinforced_count: int) -> str:
    """Scout-Report lifecycle tag. Terminal states (resolved/faded/resolving)
    win over per-run events; otherwise the latest run's last_change is the label."""
    if status in (Status.RESOLVED, Status.FADED, Status.RESOLVING):
        return status
    if last_change in (Change.RELAPSED, Change.REACTIVATED, Change.FADING, Change.NEW, Change.REINFORCED):
        return last_change
    return Change.REINFORCED if reinforced_count > 1 else Change.NEW


# ── MemoryAgent ───────────────────────────────────────────────────────────────

class MemoryAgent:
    """Composition root over one request-scoped connection.

    Owns the episodic store (Tier 1), the consolidator (write), and all Tier 2/3
    read queries (patterns, concepts, frameworks, scores, focus, briefing).
    """

    def __init__(self, conn: sqlite3.Connection, user_id: str = config.DEV_USER_ID):
        self.conn = conn
        self.episodes = EpisodicStore(conn, user_id)
        self.consolidator = Consolidator(conn)

    # ── Briefing ────────────────────────────────────────────────────────────

    def brief(self) -> dict:
        """Assemble memory, generate the briefing, store it, return it with its grounding."""
        ctx = self.briefing_context()
        reply = qwen.chat(
            qwen.render_prompt("briefing_user.jinja", ctx=ctx),
            system=qwen.render_prompt("briefing_system.jinja"),
            model=config.QWEN_CHAT_MODEL,
        )
        content = (reply or "").strip()
        cur = self.conn.execute(
            "INSERT INTO briefings (content, context_json) VALUES (?, ?)",
            (content, json.dumps(ctx)),
        )
        return {"briefing_id": cur.lastrowid, "content": content, "grounded_in": ctx}

    def latest_brief(self) -> dict | None:
        """The most recent stored briefing, with its grounding, or None."""
        row = self.conn.execute(
            "SELECT id, content, context_json, created_at FROM briefings ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return {"briefing_id": row["id"], "content": row["content"],
                "grounded_in": json.loads(row["context_json"]), "created_at": row["created_at"]}

    # ── Session deletion ────────────────────────────────────────────────────

    def delete_session(self, session_id: int) -> dict:
        """Delete a session and its episodic records, recalculate scores by
        reversing EWMA, and leave pattern/concept state transitions untouched.

        Pattern/concept status and framework health are NOT recalculated because
        state transitions are hard to reverse deterministically (e.g., if an
        "improving" event is deleted, it's unclear whether a subsequent "resolved"
        should revert to "active" or "resolving"). Scores CAN be reversed because
        the implicit rating is derivable from consecutive score_history entries.
        """
        row = self.conn.execute(
            "SELECT id FROM sessions WHERE id=?", (session_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Session not found")

        # 1. Reverse EWMA scores before deleting score_history (need the old data).
        self._reverse_scores_for_deletion(session_id)

        # 2. Delete session-specific episodic data.
        self.conn.execute("DELETE FROM observations WHERE session_id=?", (session_id,))
        self.conn.execute("DELETE FROM score_history WHERE session_id=?", (session_id,))
        self.conn.execute(
            "DELETE FROM embeddings WHERE kind='session' AND ref_id=?", (session_id,)
        )
        self.conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))

        # 3. Clean up evidence_json: remove the deleted session_id from every
        #    pattern's supporting-evidence list so "seen N×" stays accurate.
        #    Track patterns that become orphaned (no evidence left).
        orphaned_patterns: list[int] = []
        for p in self.conn.execute("SELECT id, evidence_json, reinforced_count FROM patterns"):
            try:
                evidence = json.loads(p["evidence_json"] or "[]")
            except (json.JSONDecodeError, TypeError):
                continue
            cleaned = [sid for sid in evidence if sid != session_id]
            if len(cleaned) != len(evidence):
                self.conn.execute(
                    "UPDATE patterns SET evidence_json=? WHERE id=?",
                    (json.dumps(cleaned), p["id"]),
                )
            if not cleaned and p["reinforced_count"] == 1:
                orphaned_patterns.append(p["id"])

        # 4. Clean up orphaned patterns: empty evidence_json + reinforced_count == 1
        #    means the pattern was introduced by the deleted session and never
        #    reinforced by any later session — safe to delete regardless of whether
        #    the session was the latest.
        for pid in orphaned_patterns:
            self.conn.execute("DELETE FROM embeddings WHERE kind='pattern' AND ref_id=?", (pid,))
            self.conn.execute("DELETE FROM patterns WHERE id=?", (pid,))

        # Remove concepts that now have zero member patterns.
        self.conn.execute(
            "DELETE FROM concepts WHERE id NOT IN ("
            "SELECT DISTINCT concept_id FROM patterns WHERE concept_id IS NOT NULL)"
        )

        return {"deleted_session_id": session_id}

    def _reverse_scores_for_deletion(self, session_id: int) -> None:
        """Recalculate dimension scores by reversing the EWMA for the deleted session.

        Derives each session's implicit rating from consecutive score_history entries,
        then recomputes scores for remaining sessions from the baseline (50), skipping
        the deleted session. Updates both score_history and dimension_scores.
        """
        alpha = config.EWMA_ALPHA

        for dim in DIMENSIONS:
            rows = self.conn.execute(
                "SELECT id, session_id, score FROM score_history "
                "WHERE dimension=? ORDER BY session_id",
                (dim,),
            ).fetchall()
            if not rows:
                continue

            # Derive implicit ratings from consecutive scores.
            # rating_i = (score_i - (1 - alpha) * score_prev) / alpha
            prev_score = 50.0  # baseline
            entries: list[tuple[int, int, float, float]] = []  # (row_id, session_id, rating, old_score)
            for r in rows:
                rating = (r["score"] - (1 - alpha) * prev_score) / alpha
                entries.append((r["id"], r["session_id"], rating, r["score"]))
                prev_score = r["score"]

            # Recompute scores for remaining sessions, skipping the deleted one.
            prev_score = 50.0
            last_score = 50.0
            for row_id, sid, rating, _old_score in entries:
                if sid == session_id:
                    continue
                new_score = alpha * rating + (1 - alpha) * prev_score
                self.conn.execute(
                    "UPDATE score_history SET score=? WHERE id=?",
                    (round(new_score, 6), row_id),
                )
                prev_score = new_score
                last_score = new_score

            # Update the current dimension score.
            self.conn.execute(
                "UPDATE dimension_scores SET score=?, updated_at=datetime('now') WHERE dimension=?",
                (round(last_score, 6), dim),
            )

    # ── Patterns (Tier 2 read) ──────────────────────────────────────────────

    def list_patterns(self, include_faded: bool = False) -> list[dict]:
        """Scout Report data: active/resolving/resolved by default (faded hidden), severity desc."""
        statuses = (LIFECYCLE_STATUSES if include_faded
                    else (Status.ACTIVE, Status.RESOLVING, Status.RESOLVED))
        placeholders = ",".join("?" for _ in statuses)
        rows = self.conn.execute(
            f"SELECT p.*, c.label AS concept, c.framework AS framework "
            f"FROM patterns p LEFT JOIN concepts c ON c.id = p.concept_id "
            f"WHERE p.status IN ({placeholders}) ORDER BY p.severity DESC, p.id DESC",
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

    # ── Scores (stroke axis, Tier 3) ────────────────────────────────────────

    def get_scores(self) -> dict:
        """Six dimension scores (each with its delta vs last session) + overall."""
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
        return {"dimensions": dims, "overall": overall}

    def recent_score_deltas(self) -> dict[str, float]:
        """Per-dimension latest-minus-previous score from score_history (0.0 if <2 points)."""
        return self._latest_delta("score_history", "dimension", "score", DIMENSIONS)

    # ── Concepts (framework axis, Tier 2.5) ─────────────────────────────────

    def list_concepts(self) -> list[dict]:
        """The emergent framework → concept → pattern tree.

        severity is stored in the DB (recomputed at each slow run). valence_state
        and status are derived on read from member lifecycle states.
        """
        members_by_concept: dict[int, list[dict]] = {}
        for p in self.conn.execute(
            "SELECT id, statement, dimension, severity, status, last_change, concept_id "
            "FROM patterns WHERE concept_id IS NOT NULL ORDER BY concept_id, severity DESC, id"
        ):
            members_by_concept.setdefault(p["concept_id"], []).append(
                {"id": p["id"], "statement": p["statement"], "dimension": p["dimension"],
                 "severity": round(p["severity"], 2), "status": p["status"],
                 "last_change": p["last_change"]}
            )

        out = []
        for c in self.conn.execute(
            "SELECT id, label, framework, severity, last_change FROM concepts "
            "ORDER BY framework, id"
        ).fetchall():
            members = members_by_concept.get(c["id"], [])
            out.append({
                "id": c["id"], "label": c["label"], "framework": c["framework"],
                "severity": round(c["severity"], 2),
                "last_change": c["last_change"],
                "valence_state": _concept_valence(members),
                "status": Status.ACTIVE if any(
                    m["status"] in (Status.ACTIVE, Status.RESOLVING) for m in members
                ) else Status.FADED,
                "members": members,
            })
        out.sort(key=lambda c: (c["framework"], -c["severity"], c["id"]))
        return out

    # ── Frameworks (framework axis, Tier 3) ─────────────────────────────────

    def framework_health(self) -> list[dict]:
        """Per-framework dashboard signal, computed on read.

        health = 100 * (1 - severity), where severity = concept_severity() over
        ALL patterns docked to this framework (resolved → 0, lifting health).
        band = worst concept valence; trend = latest−previous health delta.
        """
        by_fw: dict[str, list[dict]] = {}
        for c in self.list_concepts():
            by_fw.setdefault(c["framework"], []).append(c)
        trends = self._framework_trends()
        out = []
        for fw in FRAMEWORKS:
            fcs = by_fw.get(fw, [])
            all_members = [m for c in fcs for m in c["members"]]
            severity = self.consolidator.concept_severity(all_members)
            live = [c for c in fcs if c["valence_state"] in ("weakness", "regressed")]
            out.append({
                "framework": fw,
                "health": round(100 * (1 - severity), 1),
                "severity": round(severity, 2),
                "band": _framework_band(fcs),
                "trend": trends.get(fw, 0.0),
                "breadth": len(live),
                "concepts": fcs,
            })
        return out

    def _framework_trends(self) -> dict[str, float]:
        """Per-framework latest-minus-previous health (0.0 if <2 snapshots)."""
        return self._latest_delta("framework_score_history", "framework", "health", FRAMEWORKS)

    # ── Focus (cross-axis) ──────────────────────────────────────────────────

    def get_focus(self, *, frameworks: list[dict] | None = None,
                  scores: dict | None = None) -> dict:
        """Dual-axis focus: weakest stroke dimension + lowest-health framework.

        Stroke focus = weakest dimension that carries active patterns (so its top-2
        patterns give an actionable "why"), falling back to the plain lowest-scoring
        dimension when none have patterns.
        Framework focus = lowest-health framework with a live weakness.
        Returns None for either axis when there is no meaningful signal. Callers that
        already hold framework_health()/get_scores() results pass them in to avoid
        recomputing them.
        """
        if scores is None:
            scores = self.get_scores()
        if frameworks is None:
            frameworks = self.framework_health()
        dims = scores["dimensions"]
        stroke_dim = None
        if dims:
            with_patterns = {
                r["dimension"] for r in self.conn.execute(
                    "SELECT DISTINCT dimension FROM patterns WHERE status='active'")
            }
            actionable = [d for d in dims if d["dimension"] in with_patterns]
            stroke_dim = min(actionable or dims, key=lambda d: d["score"])

        stroke_patterns = []
        if stroke_dim:
            stroke_patterns = [
                {"id": p["id"], "statement": p["statement"],
                 "severity": round(p["severity"], 2)}
                for p in self.conn.execute(
                    "SELECT id, statement, severity FROM patterns "
                    "WHERE dimension=? AND status='active' ORDER BY severity DESC LIMIT 2",
                    (stroke_dim["dimension"],)
                )
            ]

        fw = _pick_focus_framework(frameworks)

        return {
            "stroke": {
                "dimension": stroke_dim["dimension"],
                "score": stroke_dim["score"],
                "top_patterns": stroke_patterns,
            } if stroke_dim else None,
            "framework": {
                "framework": fw["framework"],
                "health": fw["health"],
                "band": fw["band"],
            } if fw else None,
        }

    # ── Briefing packet ─────────────────────────────────────────────────────

    def briefing_context(self) -> dict:
        """The bounded memory packet the briefing reasons over.

        Assembled, not dumped: dual-axis focus + framework landscape with trends +
        stroke scores with deltas + active/resolved/relapsed patterns. ~1-2k tokens
        regardless of history length.
        """
        patterns = self.list_patterns()
        frameworks = self.framework_health()
        scores = self.get_scores()

        return {
            "focus": self.get_focus(frameworks=frameworks, scores=scores),
            "frameworks": [
                {"framework": f["framework"], "health": f["health"], "band": f["band"],
                 "trend": f["trend"], "concepts": [
                     {"label": c["label"], "valence_state": c["valence_state"],
                      "severity": c["severity"]}
                     for c in f["concepts"]
                 ]}
                for f in frameworks
            ],
            "scores": scores["dimensions"],
            "patterns": {
                "active": [
                    {"statement": p["statement"], "dimension": p["dimension"],
                     "severity": round(p["severity"], 2), "seen": p["seen"],
                     "tag": p.get("tag")}
                    for p in patterns if p["status"] == Status.ACTIVE
                ][:config.BRIEFING_TOP_PATTERNS],
                "resolved": [
                    {"statement": p["statement"], "dimension": p["dimension"]}
                    for p in patterns if p["status"] == Status.RESOLVED
                ],
                "relapsed": [
                    {"statement": p["statement"], "dimension": p["dimension"],
                     "severity": round(p["severity"], 2)}
                    for p in patterns if p.get("last_change") == Change.RELAPSED
                ],
            },
        }

    # ── Internal helpers ────────────────────────────────────────────────────

    def _latest_delta(self, table: str, key_col: str, val_col: str,
                      keys: tuple[str, ...]) -> dict[str, float]:
        """Latest-minus-previous delta for each key in a history table (0.0 if <2 rows).

        Single window-function query fetches the two most-recent rows per key; the
        delta is computed in-memory (avoids one query per key).
        """
        latest: dict[str, list[float]] = {}
        for r in self.conn.execute(
            f"SELECT {key_col} AS k, {val_col} AS v FROM ("
            f"  SELECT {key_col}, {val_col}, "
            f"    ROW_NUMBER() OVER (PARTITION BY {key_col} ORDER BY id DESC) AS rn "
            f"  FROM {table}"
            f") WHERE rn <= 2 ORDER BY {key_col}, rn"
        ):
            latest.setdefault(r["k"], []).append(r["v"])
        out: dict[str, float] = {}
        for k in keys:
            vals = latest.get(k, [])
            out[k] = round(vals[0] - vals[1], 1) if len(vals) >= 2 else 0.0
        return out