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


def concept_severity(members: list[dict]) -> float:
    """Concept severity = mean of member pattern severities (§6.3). Empty → 0.0.

    A `resolved` member counts as ~0 — a fixed weakness is no longer loud, so resolving a
    sub-mechanism drags the concept (and its framework health) DOWN, not up. `faded` members
    keep their (low) severity so a dormant history reads low but non-zero. Computed on read,
    so fast-loop member decay flows through immediately.
    """
    if not members:
        return 0.0
    vals = [0.0 if m["status"] == Status.RESOLVED else m["severity"] for m in members]
    return round(sum(vals) / len(vals), 6)


def concept_valence(members: list[dict]) -> str:
    """A concept's valence from its members' lifecycle (§6.3): a relapsed member → 'regressed';
    any active → 'weakness'; any resolving → 'improving'; else (all resolved/faded) → 'consolidated'."""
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
    if "regressed" in valences:
        return "regressed"
    if "weakness" in valences:
        return "weakness"
    if "improving" in valences:
        return "improving"
    return "consolidated"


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
        """Scouting Report data: active/resolving/resolved by default (faded hidden), severity desc."""
        statuses = (LIFECYCLE_STATUSES if include_faded
                    else (Status.ACTIVE, Status.RESOLVING, Status.RESOLVED))
        placeholders = ",".join("?" for _ in statuses)
        rows = self.conn.execute(
            f"SELECT * FROM patterns WHERE status IN ({placeholders}) ORDER BY severity DESC, id DESC",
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

    def current_focus(self) -> str | None:
        """Root-cause framework: the lowest-health framework that still has a live
        (weakness/regressed) concept, else None. Replaces the old stroke-axis rule — mechanism
        patterns are `general`, so that returned None; the limiter lives on the framework axis."""
        live = [f for f in self.framework_health() if f["band"] in ("weakness", "regressed")]
        return min(live, key=lambda f: f["health"])["framework"] if live else None

    def get_focus(self) -> dict:
        """Dual-axis focus: the weakest stroke dimension + the lowest-health framework.

        Stroke focus = the dimension with the lowest score, plus its top-2 active
        patterns by severity. Framework focus = the lowest-health framework with a
        live weakness/regressed concept. Returns None for either axis when there is
        no meaningful signal (e.g. no active patterns, or all frameworks healthy).
        """
        scores = self.get_scores()
        dims = scores["dimensions"]
        stroke_dim = min(dims, key=lambda d: d["score"]) if dims else None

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

        frameworks = self.framework_health()
        live = [f for f in frameworks if f["band"] in ("weakness", "regressed")]
        fw_focus = min(live, key=lambda f: f["health"]) if live else None

        return {
            "stroke": {
                "dimension": stroke_dim["dimension"],
                "score": stroke_dim["score"],
                "top_patterns": stroke_patterns,
            } if stroke_dim else None,
            "framework": {
                "framework": fw_focus["framework"],
                "health": fw_focus["health"],
                "band": fw_focus["band"],
            } if fw_focus else None,
        }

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
        into them. severity is stored in the DB (recomputed at each slow run) so the
        Scout Report reads it without re-aggregating. valence_state and status are still
        derived on read from member lifecycle states.
        """
        out = []
        for c in self.conn.execute(
            "SELECT id, label, framework, severity, last_change FROM concepts "
            "ORDER BY framework, id"
        ).fetchall():
            members = [
                {"id": p["id"], "statement": p["statement"], "dimension": p["dimension"],
                 "severity": round(p["severity"], 2), "status": p["status"],
                 "last_change": p["last_change"]}
                for p in self.conn.execute(
                    "SELECT id, statement, dimension, severity, status, last_change FROM patterns "
                    "WHERE concept_id=? ORDER BY severity DESC, id", (c["id"],)
                )
            ]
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

    def framework_health(self) -> list[dict]:
        """Per-framework dashboard signal (§7), all derived on read.

        `health` is the inverse of severity (higher = better): severity =
        `concept_severity()` over ALL patterns docked to this framework (resolved
        members count as ~0, lifting health). `band` = worst member valence;
        `trend` = latest−previous health from the snapshot table.
        """
        concepts = self.list_concepts()
        by_fw: dict[str, list[dict]] = {}
        for c in concepts:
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
        """Per-framework latest-minus-previous health from framework_score_history (0.0 if <2)."""
        out: dict[str, float] = {}
        for fw in FRAMEWORKS:
            rows = self.conn.execute(
                "SELECT health FROM framework_score_history WHERE framework=? ORDER BY id DESC LIMIT 2",
                (fw,),
            ).fetchall()
            out[fw] = round(rows[0]["health"] - rows[1]["health"], 1) if len(rows) >= 2 else 0.0
        return out

    def briefing_context(self) -> dict:
        """The bounded memory packet the briefing reasons over (§8).

        Assembled, not dumped: dual-axis focus + framework landscape with trends +
        stroke scores with deltas + active/resolved/relapsed patterns. ~1-2k tokens
        regardless of history length. The LLM receives a structured view: "here is
        what to work on, here is the overall picture."
        """
        focus = self.get_focus()
        frameworks = self.framework_health()
        scores = self.get_scores()
        patterns = self.list_patterns()

        active = [p for p in patterns if p["status"] == Status.ACTIVE][:config.BRIEFING_TOP_PATTERNS]
        resolved = [p for p in patterns if p["status"] == Status.RESOLVED]
        relapsed = [p for p in patterns if p.get("last_change") == Change.RELAPSED]

        return {
            "focus": focus,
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
                    for p in active
                ],
                "resolved": [
                    {"statement": p["statement"], "dimension": p["dimension"]}
                    for p in resolved
                ],
                "relapsed": [
                    {"statement": p["statement"], "dimension": p["dimension"],
                     "severity": round(p["severity"], 2)}
                    for p in relapsed
                ],
            },
        }
