"""Tier 2/3 read facade: queries over semantic patterns + dimension scores.

`Memory` wraps a request-scoped connection and answers "what does Rally know" — the
read side shared by the API (`main.py`), the briefing, and the dashboard. The WRITE
side (consolidation severity math, decay, EWMA) lives in `consolidate.py`. Episodic
truth is never touched here; patterns and scores are derived views (PLAN.md §4.1, §9).
"""

import json
import sqlite3

from . import config
from .models import DIMENSIONS, FRAMEWORKS, LIFECYCLE_STATUSES, Change, Status

### ── Module-level helpers ### ──────────────
 
def concept_severity(members: list[dict]) -> float:
    """Mean of member severities; resolved members count as ~0. Empty → 0.0."""
    if not members:
        return 0.0
    vals = [0.0 if m["status"] == Status.RESOLVED else m["severity"] for m in members]
    return round(sum(vals) / len(vals), 6)


def concept_valence(members: list[dict]) -> str:
    """A concept's valence from its members' lifecycle (§6.3): relapsed → regressed;
    any active → weakness; any resolving → improving; else consolidated."""
    if any(m.get("last_change") == Change.RELAPSED for m in members):
        return "regressed"
    statuses = {m["status"] for m in members}
    if Status.ACTIVE in statuses:
        return "weakness"
    if Status.RESOLVING in statuses:
        return "improving"
    return "consolidated"


def framework_band(concepts: list[dict]) -> str:
    """A framework's band from its concepts' valence: regressed > weakness > improving > consolidated."""
    valences = {c["valence_state"] for c in concepts}
    for band in ("regressed", "weakness", "improving"):
        if band in valences:
            return band
    return "consolidated"


def pick_focus_framework(frameworks: list[dict]) -> dict | None:
    """Lowest-health framework with a live weakness/regressed band, else None."""
    live = [f for f in frameworks if f["band"] in ("weakness", "regressed")]
    return min(live, key=lambda f: f["health"]) if live else None


def _pattern_tag(status: str, last_change: str | None, reinforced_count: int) -> str:
    """Scout-Report lifecycle tag (§5). Terminal states (resolved/faded/resolving)
    win over per-run events; otherwise the latest run's last_change is the label."""
    if status in (Status.RESOLVED, Status.FADED, Status.RESOLVING):
        return status
    if last_change in (Change.RELAPSED, Change.REACTIVATED, Change.FADING, Change.NEW, Change.REINFORCED):
        return last_change
    return Change.REINFORCED if reinforced_count > 1 else Change.NEW


### ── Memory: read/query layer ### ───────────────────────────────────────────────

class Memory:
    """query/comsume layer over patterns, concepts, framework."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ── Patterns ───────────────────────────────────────────────────────────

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

    # ── Scores (stroke axis) ───────────────────────────────────────────────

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

    # ── Concepts (framework axis, Tier 2.5) ────────────────────────────────

    def list_concepts(self) -> list[dict]:
        """The emergent framework → concept → pattern tree.

        severity is stored in the DB (recomputed at each slow run). valence_state
        and status are derived on read from member lifecycle states.
        """
        # One query for all docked patterns, grouped by concept in-memory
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
                "valence_state": concept_valence(members),
                "status": Status.ACTIVE if any(
                    m["status"] in (Status.ACTIVE, Status.RESOLVING) for m in members
                ) else Status.FADED,
                "members": members,
            })
        out.sort(key=lambda c: (c["framework"], -c["severity"], c["id"]))
        return out

    # ── Frameworks (framework axis, Tier 3) ────────────────────────────────

    def framework_health(self) -> list[dict]:
        """Per-framework dashboard signal (§7), computed on read.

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
            severity = concept_severity(all_members)
            live = [c for c in fcs if c["valence_state"] in ("weakness", "regressed")]
            out.append({
                "framework": fw,
                "health": round(100 * (1 - severity), 1),
                "severity": round(severity, 2),
                "band": framework_band(fcs),
                "trend": trends.get(fw, 0.0),
                "breadth": len(live),
                "concepts": fcs,
            })
        return out

    def _framework_trends(self) -> dict[str, float]:
        """Per-framework latest-minus-previous health (0.0 if <2 snapshots)."""
        return self._latest_delta("framework_score_history", "framework", "health", FRAMEWORKS)

    # ── Focus (cross-axis) ─────────────────────────────────────────────────

    def get_focus(self, *, frameworks: list[dict] | None = None,
                  scores: dict | None = None) -> dict:
        """Dual-axis focus: weakest stroke dimension + lowest-health framework.

        Stroke focus = weakest dimension that carries active patterns (so its top-2
        patterns give an actionable "why"), falling back to the plain lowest-scoring
        dimension when none have patterns.
        Framework focus = lowest-health framework with a live weakness.
        Returns None for either axis when there is no meaningful signal. Callers that
        already hold `framework_health()`/`get_scores()` results pass them in to avoid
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

        fw = pick_focus_framework(frameworks)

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

    # ── Briefing packet ────────────────────────────────────────────────────

    def briefing_context(self) -> dict:
        """The bounded memory packet the briefing reasons over (§8).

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

    # ── Internal helpers ───────────────────────────────────────────────────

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