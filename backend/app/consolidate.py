"""Consolidation: the memory core's reflection step (PLAN.md §4.1).

`Consolidator` wraps a request-scoped connection and owns BOTH reflection jobs end to
end — nothing floats at module scope. Read the class top-down:

    run_pattern  → propose_ops → (reduce_evidence / pattern_transition) → apply_ops   (fast, §5)
    run_concepts → propose_concept_ops → apply_concept_ops                            (slow, §6)

Instance methods touch the DB (cursor, load, apply, log). Pure logic — the LLM-output
parsers, the state machine, and the small math — are `@staticmethod`s grouped in the class
so they're deterministic and unit-testable (`Consolidator.parse_ops(...)`, no instance
needed) yet clearly OWNED by the consolidator. Both loops share one propose→apply→log spine
(`_reflect`) and one parameterized cursor/run-log pair. Failure never corrupts state — the
run is logged 'failed', the cursor stays put, patterns/scores are untouched. (Reads of the
resulting patterns/scores/concepts live in memory.py.)
"""

import json
import re
import sqlite3

from . import config, qwen
from .models import DIMENSIONS, FRAMEWORKS, LIFECYCLE_STATUSES, STROKES, Change, Evidence, Status


class ConsolidationError(ValueError):
    """Raised when the model's consolidation output can't be parsed into ops."""


_FAST_CURSOR = "consolidation_cursor"   # meta key: last session id the fast loop consumed
_CONCEPT_CURSOR = "concept_cursor"      # meta key: last session id the slow loop ran at


class Consolidator:
    """Both reflection jobs over one request-scoped connection: the fast per-session loop
    (`run_pattern`) and the slow concept loop (`run_concepts`). They share one
    propose→apply→log spine (`_reflect`) and one parameterized cursor/run-log pair — a loop
    supplies only its own gather + apply + which meta cursor / *_runs table to use."""

    _DIFF_KEYS = tuple(Change)  # every last_change event doubles as a diff-count key

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    ### ── Shared reflection infrastructure ── ###
    def _reflect(self, propose_fn, apply_fn, log_fn) -> tuple[str, dict | None, int]:
        """Propose→apply→log spine with the §4.1 fail-safe discipline centralized here.

        One Qwen call PROPOSES ops; a propose/parse failure is caught, logged 'failed'
        with empty ops, and returned WITHOUT applying — memory is never corrupted. On
        success, ops are APPLIED and the run is logged 'ok'. Callers advance their cursor
        only when status == 'ok'. Returns (status, diff_or_None, run_id).
        """
        try:
            ops = propose_fn()
        except Exception as e:  # LLM/parse failure — never corrupt state
            return "failed", None, log_fn({}, "failed", str(e))
        diff = apply_fn(ops)
        return "ok", diff, log_fn(diff, "ok", None)

    def _get_cursor(self, key: str) -> int:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return int(row["value"]) if row else 0

    def _set_cursor(self, key: str, value: int) -> None:
        self.conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )

    def _log_run(self, table: str, ops_applied: dict, status: str = "ok",
                 error: str | None = None, **extra) -> int:
        """Insert a provenance row into a *_runs table. `extra` carries the table-specific
        columns (cursor_start/cursor_end for the fast loop, patterns_scanned for the slow).
        `table` and column names are internal literals, never user input."""
        cols = [*extra.keys(), "ops_json", "status", "error"]
        vals = [*extra.values(), json.dumps(ops_applied), status, error]
        placeholders = ",".join("?" for _ in cols)
        cur = self.conn.execute(
            f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders})", vals
        )
        return cur.lastrowid

    def _max_session_id(self) -> int:
        return self.conn.execute("SELECT MAX(id) AS m FROM sessions").fetchone()["m"] or 0

    ### ── Fast loop (§5): match new observations to patterns, transition each per session ── ###
    def _load_observations(self, session_ids) -> list[dict]:
        placeholders = ",".join("?" for _ in session_ids)
        rows = self.conn.execute(
            f"SELECT id, session_id, stroke, situation, outcome, error_pattern, "
            f"evidence_type, recurrence_marker, intensity "
            f"FROM observations WHERE session_id IN ({placeholders}) ORDER BY session_id, id",
            session_ids,
        ).fetchall()
        return [dict(r) for r in rows]

    def _load_patterns(self) -> list[dict]:
        # All lifecycle states are shown so the model can match an issue back onto a
        # resolved/faded pattern — that match is what the state machine turns into a relapse.
        placeholders = ",".join("?" for _ in LIFECYCLE_STATUSES)
        rows = self.conn.execute(
            f"SELECT id, statement, dimension, severity, status FROM patterns "
            f"WHERE status IN ({placeholders}) ORDER BY id",
            list(LIFECYCLE_STATUSES),
        ).fetchall()
        return [dict(r) for r in rows]
    

    def _load_obs_by_id(self, ids: list[int]) -> dict[int, dict]:
        uniq = sorted(set(ids))
        if not uniq:
            return {}
        placeholders = ",".join("?" for _ in uniq)
        rows = self.conn.execute(
            f"SELECT id, session_id, evidence_type, recurrence_marker FROM observations "
            f"WHERE id IN ({placeholders})",
            uniq,
        ).fetchall()
        return {
            r["id"]: {"session_id": r["session_id"], "evidence_type": r["evidence_type"],
                      "recurrence_marker": bool(r["recurrence_marker"])}
            for r in rows
        }

    def _insert_new(self, items, obs, session_ids) -> set[int]:
        """Insert each new pattern (active, severity 0.5); evidence = its observations'
        sessions, or the run's sessions if the model gave no observation_ids."""
        created: set[int] = set()
        for item in items:
            sids = sorted({obs[o]["session_id"] for o in item["observation_ids"] if o in obs}) \
                or sorted(set(session_ids))
            cur = self.conn.execute(
                """INSERT INTO patterns (statement, dimension, severity, reinforced_count,
                   evidence_json, status, last_change)
                   VALUES (?, ?, ?, 1, ?, ?, ?)""",
                (item["statement"], item["dimension"], config.NEW_PATTERN_SEVERITY,
                 json.dumps(sids), Status.ACTIVE, Change.NEW),
            )
            created.add(cur.lastrowid)
        return created

    def _update_pattern(self, pid: int, s: dict, evidence_json: str | None) -> None:
        """Write a transitioned pattern. evidence_json/last_reinforced_at update only
        when the pattern was actually mentioned this run (evidence_json is not None)."""
        self.conn.execute(
            """UPDATE patterns SET status=?, severity=?, reinforced_count=?, improvement_count=?,
               relapse_count=?, runs_since_last_issue=?, last_change=?,
               evidence_json=COALESCE(?, evidence_json),
               last_reinforced_at=CASE WHEN ? IS NULL THEN last_reinforced_at ELSE datetime('now') END
               WHERE id=?""",
            (s["status"], s["severity"], s["reinforced_count"], s["improvement_count"],
             s["relapse_count"], s["runs_since_last_issue"], s["last_change"],
             evidence_json, evidence_json, pid),
        )

    def _score(self, ratings, score_session_id) -> None:
        for dimension, rating in ratings.items():
            row = self.conn.execute(
                "SELECT score FROM dimension_scores WHERE dimension=?", (dimension,)
            ).fetchone()
            if row is None:
                continue  # only the six seeded dimensions are scored
            score = config.EWMA_ALPHA * rating + (1 - config.EWMA_ALPHA) * row["score"]
            self.conn.execute(
                "UPDATE dimension_scores SET score=?, updated_at=datetime('now') WHERE dimension=?",
                (score, dimension),
            )
            self.conn.execute(
                "INSERT INTO score_history (session_id, dimension, score) VALUES (?, ?, ?)",
                (score_session_id, dimension, score),
            )

    @staticmethod
    def propose_ops(observations: list[dict], patterns: list[dict]) -> dict:
        """Ask Qwen to connect observations to patterns; returns a validated ops dict."""
        reply = qwen.chat(
            qwen.render_prompt("pattern_user.jinja", observations=observations, patterns=patterns),
            system=qwen.render_prompt("pattern_system.jinja"),
            model=config.QWEN_CHAT_MODEL,
        )
        return Consolidator.parse_ops(reply, {p["id"] for p in patterns}, {o["id"] for o in observations})

    @staticmethod
    def parse_ops(raw: str, known_pattern_ids: set[int], known_obs_ids: set[int]) -> dict:
        """Parse model output into a validated ops dict (§5 contract).

        The model only CONNECTS observations to patterns: `matches` links an observation
        to an existing pattern, `new_patterns` groups still-untracked observations.
        strengthen/resolve/relapse are NOT proposed here — code derives them from each
        observation's evidence_type. Ids outside the shown sets are dropped.

        Raises:
            ConsolidationError: if `raw` is not a JSON object.
        """
        text = Consolidator._strip_fences(raw)
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError) as e:
            raise ConsolidationError(f"not JSON: {e}") from e
        if not isinstance(data, dict):
            raise ConsolidationError("expected a JSON object")
        return {
            "matches": Consolidator._clean_matches(data.get("matches"), known_pattern_ids, known_obs_ids),
            "new_patterns": Consolidator._clean_new_patterns(data.get("new_patterns"), known_obs_ids),
            "session_ratings": Consolidator._clean_ratings(data.get("session_ratings")),
        }

    @staticmethod
    def _strip_fences(text: str) -> str:
        text = text.strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
            text = re.sub(r"\n?```$", "", text)
        return text.strip()

    @staticmethod
    def _coerce_dimension(value: object) -> str:
        s = str(value).strip().lower() if value is not None else "general"
        return s if s in STROKES else "general"

    @staticmethod
    def _clean_int_ids(value: object, known: set[int]) -> list[int]:
        """Ints from `value` that are in `known`, de-duplicated, order-preserving."""
        out: list[int] = []
        for v in value if isinstance(value, list) else []:
            try:
                i = int(v)
            except (TypeError, ValueError):
                continue
            if i in known and i not in out:
                out.append(i)
        return out

    @staticmethod
    def _clean_matches(value: object, known_pattern_ids: set[int], known_obs_ids: set[int]) -> list[dict]:
        """observation→pattern links; both ids must be known, one match per observation."""
        if not isinstance(value, list):
            return []
        out, seen_obs = [], set()
        for item in value:
            if not isinstance(item, dict):
                continue
            try:
                oid, pid = int(item.get("observation_id")), int(item.get("pattern_id"))
            except (TypeError, ValueError):
                continue
            if oid in known_obs_ids and pid in known_pattern_ids and oid not in seen_obs:
                seen_obs.add(oid)
                out.append({"observation_id": oid, "pattern_id": pid})
        return out

    @staticmethod
    def _clean_new_patterns(value: object, known_obs_ids: set[int]) -> list[dict]:
        if not isinstance(value, list):
            return []
        out = []
        for item in value:
            if not isinstance(item, dict):
                continue
            statement = str(item.get("statement", "")).strip()
            if not statement:
                continue
            out.append({
                "statement": statement,
                "dimension": Consolidator._coerce_dimension(item.get("dimension")),
                "observation_ids": Consolidator._clean_int_ids(item.get("observation_ids"), known_obs_ids),
            })
        return out

    @staticmethod
    def _clean_ratings(value: object) -> dict:
        if not isinstance(value, dict):
            return {}
        out = {}
        for dim, rating in value.items():
            d = str(dim).strip().lower()
            if d not in DIMENSIONS:
                continue
            try:
                r = float(rating)
            except (TypeError, ValueError):
                continue
            out[d] = min(100.0, max(0.0, r))
        return out

    # ── State machine: calculate status based on transition-table cell ── #
    @staticmethod
    def reduce_evidence(observations: list[dict]) -> tuple[str, bool]:
        """Reduce a pattern's matched observations to (dominant_evidence, recurrence).

        Only VALENCED evidence moves a pattern's status — priority issue > improvement
        > reminder (§5.2), a real fault this run dominates. `Evidence.NEUTRAL` is the
        no-signal outcome: it says nothing about a weakness, so a pattern whose only
        mentions this run are neutral — like one not mentioned at all — reduces to
        NEUTRAL and decays as untouched. This keeps neutral noise from pinning a
        weakness alive. Empty → (Evidence.NEUTRAL, False).
        """
        types = {o["evidence_type"] for o in observations}
        recurrence = any(o.get("recurrence_marker") for o in observations)
        for t in (Evidence.ISSUE, Evidence.IMPROVEMENT, Evidence.REMINDER):
            if t in types:
                return (t, recurrence)
        return (Evidence.NEUTRAL, False)

    @staticmethod
    def pattern_transition(state: dict, evidence: str, recurrence: bool) -> dict:
        """Apply the §5.3 transition for one pattern given this run's reduced evidence.

        Pure: takes/returns a state dict (status, severity, reinforced_count,
        improvement_count, relapse_count, runs_since_last_issue, last_change). A
        last_change of None means "no lifecycle change this run" (the caller skips
        the DB write). Gating signal is `issue`; `reminder` sustains without boosting;
        `neutral` (no signal — a neutral mention or an unmentioned pattern) lets an
        active pattern decay, and a long reminder/neutral streak (>= M) starts a
        gentle decay.
        """
        s = dict(state)
        status = s["status"]
        boost, decay, floor = config.STRENGTHEN_BOOST, config.DECAY_FACTOR, config.FADE_FLOOR

        if evidence == Evidence.ISSUE:
            s["severity"] += boost * (1 - s["severity"])
            s["reinforced_count"] += 1
            s["runs_since_last_issue"] = 0
            s["status"] = Status.ACTIVE
            if recurrence or status == Status.RESOLVED:
                # The player flags a regression ("又回去啦"/"again"), or a weakness we'd recorded
                # as fixed broke — a relapse, whatever the prior lifecycle state. Honoring the
                # note's own recurrence language (not only our resolved/faded marks) is what
                # catches self-reported regressions on a still-live weakness.
                s["last_change"] = Change.RELAPSED
                s["relapse_count"] += 1
            elif status == Status.FADED:
                s["last_change"] = Change.REACTIVATED  # dormant noise returned, no explicit regression
            else:  # active/resolving, no recurrence → a live weakness reinforced
                s["last_change"] = Change.REINFORCED
            return s

        # Every non-issue run is another run without a fresh fault.
        s["runs_since_last_issue"] += 1
        since = s["runs_since_last_issue"]

        if evidence == Evidence.IMPROVEMENT:
            if status == Status.RESOLVED:
                s["last_change"] = None  # already fixed; extra confirmation, no change
                return s
            s["improvement_count"] += 1
            if s["improvement_count"] >= config.RESOLVE_IMPROVEMENTS_K and since >= config.RESOLVE_SILENT_RUNS_S:
                s["status"], s["last_change"] = Status.RESOLVED, Change.RESOLVED
            else:
                s["status"], s["last_change"] = Status.RESOLVING, Change.IMPROVING
            return s

        if evidence == Evidence.REMINDER:
            if status == Status.RESOLVED:
                s["last_change"] = None  # maintenance mention on a fixed thing
                return s
            if status == Status.FADED:  # a reminder revives a dormant concern
                s["status"] = Status.ACTIVE
                s["severity"] = max(s["severity"], config.NEW_PATTERN_SEVERITY)
                s["last_change"] = Change.REACTIVATED
                return s
            # active or resolving
            if since >= config.REMINDER_ONLY_DECAY_M:  # only reminders for a while → automatic
                s["severity"] *= decay
                s["status"], s["last_change"] = (
                    (Status.FADED, Change.FADED) if s["severity"] < floor else (status, Change.FADING)
                )
            elif status == Status.ACTIVE:
                s["reinforced_count"] += 1  # a reminder is a revisit, not a severity boost
                s["last_change"] = Change.REINFORCED
            else:  # resolving held
                s["last_change"] = None
            return s

        # evidence == Evidence.NEUTRAL: no signal (a neutral mention, or not mentioned)
        if status == Status.RESOLVING and s["improvement_count"] >= config.RESOLVE_IMPROVEMENTS_K \
                and since >= config.RESOLVE_SILENT_RUNS_S:
            s["status"], s["last_change"] = Status.RESOLVED, Change.RESOLVED
            return s
        if status in (Status.ACTIVE, Status.RESOLVING):
            s["severity"] *= decay
            s["status"], s["last_change"] = (
                (Status.FADED, Change.FADED) if s["severity"] < floor else (status, Change.FADING)
            )
            return s
        s["last_change"] = None  # resolved / faded untouched → no decay, no change
        return s

    @staticmethod
    def _merge_evidence(evidence_json, session_ids) -> list[int]:
        try:
            existing = json.loads(evidence_json) if evidence_json else []
        except (json.JSONDecodeError, TypeError):
            existing = []
        return sorted(set(existing) | set(session_ids))

    @staticmethod
    def _zero() -> dict:
        return {k: 0 for k in Consolidator._DIFF_KEYS}

    def apply_ops(self, ops: dict, session_ids: list[int]) -> dict:
        """Apply consolidation ops mechanically and return the diff counts (§5).

        The model's `matches` route each observation's evidence to a pattern; code
        reduces per-pattern evidence and runs `pattern_transition`. Patterns not
        matched this run reduce to NEUTRAL (no signal → decay/hold). new_patterns are
        created and excluded from the transition pass so a pattern never fades the run
        it's born.
        """
        obs = self._load_obs_by_id(
            [m["observation_id"] for m in ops["matches"]]
            + [oid for np in ops["new_patterns"] for oid in np["observation_ids"]],
        )
        matched: dict[int, list[dict]] = {}
        for m in ops["matches"]:
            o = obs.get(m["observation_id"])
            if o is not None:
                matched.setdefault(m["pattern_id"], []).append(o)

        diff = self._zero()
        created = self._insert_new(ops["new_patterns"], obs, session_ids)
        diff[Change.NEW] = len(created)

        placeholders = ",".join("?" for _ in LIFECYCLE_STATUSES)
        for row in self.conn.execute(
            f"SELECT id, status, severity, reinforced_count, improvement_count, relapse_count, "
            f"runs_since_last_issue, evidence_json FROM patterns WHERE status IN ({placeholders})",
            list(LIFECYCLE_STATUSES),
        ).fetchall():
            if row["id"] in created:
                continue
            obs_for = matched.get(row["id"], [])
            evidence, recurrence = self.reduce_evidence(obs_for)
            state = {k: row[k] for k in ("status", "severity", "reinforced_count",
                                         "improvement_count", "relapse_count", "runs_since_last_issue")}
            state["last_change"] = None
            new = self.pattern_transition(state, evidence, recurrence)
            if new["last_change"] is None:
                continue  # no lifecycle change → no write, not counted
            sids = [o["session_id"] for o in obs_for]
            self._update_pattern(row["id"], new,
                                 json.dumps(self._merge_evidence(row["evidence_json"], sids)) if sids else None)
            diff[new["last_change"]] += 1

        self._score(ops["session_ratings"], max(session_ids))
        return diff

    def run_pattern(self) -> dict:
        """Consolidate all sessions past the cursor into patterns + scores.

        Returns {run_id, cursor_start, cursor_end, status, diff}. No new sessions →
        a zero diff (no decay). LLM/parse failure → the run is logged 'failed', the
        cursor and all patterns/scores are left untouched (safely retryable).
        """
        cursor_start = self._get_cursor(_FAST_CURSOR)
        new_sessions = self.conn.execute(
            "SELECT id, status FROM sessions WHERE id > ? ORDER BY id", (cursor_start,)
        ).fetchall()
        if not new_sessions:
            return {"run_id": None, "cursor_start": cursor_start, "cursor_end": cursor_start,
                    "status": "ok", "diff": self._zero()}

        cursor_end = new_sessions[-1]["id"]
        session_ids = [r["id"] for r in new_sessions if r["status"] == "ingested"]
        if not session_ids:
            # New sessions exist but all failed ingestion (no observations). Skip past them.
            self._set_cursor(_FAST_CURSOR, cursor_end)
            return {"run_id": None, "cursor_start": cursor_start, "cursor_end": cursor_end,
                    "status": "ok", "diff": self._zero()}

        # Only valenced observations reach the proposer. Neutral carries no signal about a
        # weakness, so it must not seed a new pattern
        observations = [o for o in self._load_observations(session_ids)
                        if o["evidence_type"] != Evidence.NEUTRAL]
        patterns = self._load_patterns()
        status, diff, run_id = self._reflect(
            (lambda: self.propose_ops(observations, patterns)) if observations
            else (lambda: {"matches": [], "new_patterns": [], "session_ratings": {}}),
            lambda ops: self.apply_ops(ops, session_ids),
            lambda d, st, err: self._log_run("consolidation_runs", d, st, err,
                                             cursor_start=cursor_start, cursor_end=cursor_end),
        )
        if status == "ok":
            self._set_cursor(_FAST_CURSOR, cursor_end)
        return {"run_id": run_id, "cursor_start": cursor_start, "cursor_end": cursor_end,
                "status": status, "diff": diff if status == "ok" else self._zero()}

    ### ── Slow loop (§6): cluster ungrouped patterns into framework concepts ── ###
    def should_run_concepts(self) -> bool:
        """Trigger = OR(sessions since last concept run >= N, unclustered active >= MIN)."""
        since = self._max_session_id() - self._get_cursor(_CONCEPT_CURSOR)
        unclustered = self.conn.execute(
            "SELECT COUNT(*) AS n FROM patterns WHERE concept_id IS NULL AND status='active'"
        ).fetchone()["n"]
        return since >= config.CONCEPT_CADENCE_N or unclustered >= config.CONCEPT_UNCLUSTERED_MIN

    def _load_unclustered_patterns(self) -> list[dict]:
        placeholders = ",".join("?" for _ in LIFECYCLE_STATUSES)
        rows = self.conn.execute(
            f"SELECT id, statement, dimension, severity, status FROM patterns "
            f"WHERE concept_id IS NULL AND status IN ({placeholders}) ORDER BY id",
            list(LIFECYCLE_STATUSES),
        ).fetchall()
        return [dict(r) for r in rows]

    def _load_concepts(self) -> list[dict]:
        rows = self.conn.execute("SELECT id, label, framework FROM concepts ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def propose_concept_ops(patterns: list[dict], concepts: list[dict]) -> dict:
        """Ask Qwen to cluster unclustered patterns into framework concepts; validated ops."""
        reply = qwen.chat(
            qwen.render_prompt("concept_user.jinja", patterns=patterns, concepts=concepts),
            system=qwen.render_prompt("concept_system.jinja", frameworks=list(FRAMEWORKS)),
            model=config.QWEN_CHAT_MODEL,
        )
        return Consolidator.parse_concept_ops(reply, {p["id"] for p in patterns}, {c["id"] for c in concepts})

    @staticmethod
    def parse_concept_ops(raw: str, known_pattern_ids: set[int], known_concept_ids: set[int]) -> dict:
        """Parse the slow-loop model output into validated concept ops (§6.2).

        `assign` links an unclustered pattern to an EXISTING concept; `new_concept` groups
        patterns into a fresh concept docked to a fixed framework. Unknown pattern/concept
        ids and non-fixed frameworks are dropped (the model can only touch what it saw).
        """
        text = Consolidator._strip_fences(raw)
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError) as e:
            raise ConsolidationError(f"not JSON: {e}") from e
        if not isinstance(data, dict):
            raise ConsolidationError("expected a JSON object")
        return {
            "assign": Consolidator._clean_assign(data.get("assign"), known_pattern_ids, known_concept_ids),
            "new_concept": Consolidator._clean_new_concepts(data.get("new_concept"), known_pattern_ids),
        }

    @staticmethod
    def _clean_assign(value: object, known_pattern_ids: set[int], known_concept_ids: set[int]) -> list[dict]:
        """pattern→existing-concept links; both ids known, one assignment per pattern."""
        if not isinstance(value, list):
            return []
        out, seen = [], set()
        for item in value:
            if not isinstance(item, dict):
                continue
            try:
                pid, cid = int(item.get("pattern_id")), int(item.get("concept_id"))
            except (TypeError, ValueError):
                continue
            if pid in known_pattern_ids and cid in known_concept_ids and pid not in seen:
                seen.add(pid)
                out.append({"pattern_id": pid, "concept_id": cid})
        return out

    @staticmethod
    def _clean_new_concepts(value: object, known_pattern_ids: set[int]) -> list[dict]:
        """New concepts; framework must be fixed, >= CONCEPT_NEW_MIN_MEMBERS known patterns,
        each pattern used by at most one new concept."""
        if not isinstance(value, list):
            return []
        out, used = [], set()
        for item in value:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", "")).strip()
            framework = str(item.get("framework", "")).strip().lower()
            if not label or framework not in FRAMEWORKS:
                continue
            pids = [p for p in Consolidator._clean_int_ids(item.get("pattern_ids"), known_pattern_ids)
                    if p not in used]
            if len(pids) < config.CONCEPT_NEW_MIN_MEMBERS:
                continue
            used.update(pids)
            out.append({"label": label, "framework": framework, "pattern_ids": pids})
        return out

    def apply_concept_ops(self, ops: dict) -> dict:
        """Apply concept ops mechanically (§6.2). new_concept creates + assigns members;
        assign links a still-unclustered pattern to an existing concept (sticky — a pattern
        already clustered is never moved). After ops, recomputes all concept severities
        from their member patterns so the stored column stays current with the snapshot."""
        created = 0
        for nc in ops["new_concept"]:
            cid = self.conn.execute(
                "INSERT INTO concepts (label, framework, last_change) VALUES (?, ?, 'new')",
                (nc["label"], nc["framework"]),
            ).lastrowid
            for pid in nc["pattern_ids"]:
                self.conn.execute(
                    "UPDATE patterns SET concept_id=? WHERE id=? AND concept_id IS NULL", (cid, pid)
                )
            created += 1

        assigned = 0
        for a in ops["assign"]:
            cur = self.conn.execute(
                "UPDATE patterns SET concept_id=? WHERE id=? AND concept_id IS NULL",
                (a["concept_id"], a["pattern_id"]),
            )
            if cur.rowcount:
                assigned += 1
                self.conn.execute(
                    "UPDATE concepts SET last_change='assigned' WHERE id=?", (a["concept_id"],)
                )

        if created or assigned:
            self._recompute_concept_severities()
        return {"assigned": assigned, "created": created}

    @staticmethod
    def concept_severity(members: list[dict]) -> float:
        """Mean of member severities; resolved members count as ~0. Empty → 0.0."""
        if not members:
            return 0.0
        vals = [0.0 if m["status"] == Status.RESOLVED else m["severity"] for m in members]
        return round(sum(vals) / len(vals), 6)

    def _recompute_concept_severities(self) -> None:
        """Recompute each concept's severity from its member patterns (mean, resolved→0).

        Called after every slow run that changes concept membership.
        """
        for c in self.conn.execute("SELECT id FROM concepts"):
            members = [
                dict(m) for m in self.conn.execute(
                    "SELECT severity, status FROM patterns WHERE concept_id=?", (c["id"],)
                )
            ]
            sev = self.concept_severity(members)
            self.conn.execute("UPDATE concepts SET severity=? WHERE id=?", (sev, c["id"]))

    def _snapshot_framework_health(self) -> None:
        """Record one health point per framework for the trend line (§7), at each slow run.

        Computes framework health directly from the DB rather than through the read
        layer, so the consolidator is self-contained.
        """
        from .models import FRAMEWORKS as _FW
        # Collect all docked patterns by framework.
        by_fw: dict[str, list[dict]] = {}
        for p in self.conn.execute(
            "SELECT p.severity, p.status, c.framework FROM patterns p "
            "JOIN concepts c ON c.id = p.concept_id"
        ):
            by_fw.setdefault(p["framework"], []).append(
                {"severity": p["severity"], "status": p["status"]}
            )
        for fw in _FW:
            members = by_fw.get(fw, [])
            severity = self.concept_severity(members)
            health = round(100 * (1 - severity), 1)
            self.conn.execute(
                "INSERT INTO framework_score_history (framework, health) VALUES (?, ?)",
                (fw, health),
            )

    def run_concepts(self) -> dict:
        """Cluster currently-unclustered patterns into concepts docked to frameworks (§6).

        Returns {run_id, status, diff:{assigned, created}}. No unclustered patterns →
        a no-op (no LLM call). LLM/parse failure → logged 'failed', the concept graph and
        cursor left untouched (retryable). Concept identity is preserved: existing concepts
        are only added to, never rewritten (v1 = assign + new_concept; no merge/split).
        """
        unclustered = self._load_unclustered_patterns()
        if not unclustered:
            return {"run_id": None, "status": "ok", "diff": {"assigned": 0, "created": 0}}
        concepts = self._load_concepts()
        status, diff, run_id = self._reflect(
            lambda: self.propose_concept_ops(unclustered, concepts),
            lambda ops: self.apply_concept_ops(ops),
            lambda d, st, err: self._log_run("concept_runs", d, st, err,
                                             patterns_scanned=len(unclustered)),
        )
        if status == "ok":
            self._set_cursor(_CONCEPT_CURSOR, self._max_session_id())
            self._snapshot_framework_health()
            return {"run_id": run_id, "status": "ok", "diff": diff}
        return {"run_id": run_id, "status": "failed", "diff": {"assigned": 0, "created": 0}}