# Memory Core Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan phase-by-phase with a review checkpoint after each phase. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add valence-typed evidence, a self-evolving framework axis, and a two-timescale consolidation loop to Rally's memory core, so `strengthened`/`resolved`/`relapsed` become deterministic and the briefing reasons at the framework level.

**Architecture:** Two axes (kept stroke axis + new emergent framework axis), three tiers (episodic → patterns → concepts), two timescales (fast per-session consolidation + slow concept clustering). The LLM proposes strict ops; code applies all math. Append-only truth (`sessions`+`observations`) is never mutated; every derived layer can be wiped and re-derived.

**Tech Stack:** Python 3 + FastAPI + SQLite (backend), Qwen (`qwen3.7-plus` chat, `qwen3-vl-plus` VL), React + Vite + Tailwind + Recharts (frontend), `pytest` (TDD, LLM faked at the `qwen.chat`/`qwen.vl_chat` seam).

Spec: [`docs/superpowers/specs/2026-07-07-memory-core-redesign-design.md`](../specs/2026-07-07-memory-core-redesign-design.md).

## Global Constraints

- **Append-only truth:** never mutate `sessions` / `observations`; patterns/concepts/scores are derived views (re-derivable from truth).
- **LLM proposes, code applies:** every strength/status/health number is computed in Python; the LLM only returns strict JSON ops. Parse defensively (drop unknown ids, coerce enums, empty-default missing keys) — reuse the existing `parse_ops` / `models.py` coercion style.
- **Failure-safe:** an LLM/parse error logs a `*_runs` row `status='failed'`, leaves the cursor + all derived state untouched (retryable). Never lose user input.
- **Elegance / conciseness (user directive):** no new tiny modules — the slow loop's write-math joins `apply_ops` in `consolidate.py`; concept/framework *reads* join `memory.py`. Reuse existing helpers (`_strip_fences`, `_clean_ids`, `_get_cursor`/`_set_cursor`, `_log_run`). Schema additions are additive columns/tables handled automatically by `db._add_missing_columns`.
- **Enums live in `models.py`** next to `STROKES`/`DIMENSIONS`: `EVIDENCE_TYPES`, `FRAMEWORKS`, pattern `STATUSES`.
- **Statements in English** regardless of note language (existing rule).
- **Tests:** `cd backend && uv run pytest` (fast, LLM faked) · `uv run pytest -m live -o addopts=""` (opt-in live). Mock only at the `qwen.*` seam.

## Module map (refined over spec §15 for elegance)

| Module | Responsibility | LLM? |
|---|---|---|
| `models.py` | data shapes + enums: `Observation` (+valence fields), `EVIDENCE_TYPES`, `FRAMEWORKS`, `STATUSES` | No |
| `schema.sql` | additive DDL (observations cols, patterns cols, `concepts`, `concept_runs`, `framework_score_history`, `concept_cursor`) | — |
| `config.py` | one tunable block (state-machine gates, slow-loop cadence, framework baseline) | — |
| `ingest.py` | Qwen extraction seam; `parse_observations` (unchanged — Pydantic absorbs new fields) | Yes |
| `sessions.py` | episodic writes; `_insert_observations` persists valence fields | No |
| `consolidate.py` | **both** reflection jobs: fast `run_consolidation` (state machine) + slow `run_concept_consolidation`; `apply_ops`, `apply_concept_ops`, all write-math | Yes |
| `memory.py` | read side: `list_patterns` (+concept grouping), `get_scores`, `current_focus` (root-cause), `list_frameworks`, concept reads, noisy-OR/health pure fns | No |
| `briefing.py` | framework-first packet assembly | Yes |
| `main.py` | endpoints: `+POST /api/concepts/consolidate`, `+GET /api/frameworks` | — |
| `prompts/` | `extraction_*`/`video_extraction_*` emit valence; new `consolidation_*` ops contract; new `concept_*` clustering | — |
| frontend | Framework Progress strip, hierarchical Scout Report, relapsed/resolving badges | — |

## Phases & review gates

Each phase leaves the system working and text-only demoable. **Stop for user review after each phase.** Phase 1 is written to full bite-sized TDD detail below; Phases 2–6 are specified to task/interface/test level and their bite-sized steps are finalized at the start of each phase (the review gate may adjust downstream detail) — these are complete task definitions, not placeholders.

- **Phase 1 — Extraction: valence-typed observations.** Foundation; no behavior change to consolidation yet.
- **Phase 2 — Fast loop: the pattern state machine.** The accuracy fix (issue/improvement/reminder/relapse, resolving, root-cause matching).
- **Phase 3 — Slow loop: concept consolidation + provenance.** The self-evolving framework tree.
- **Phase 4 — Dual-axis scoring: framework health + root-cause focus.**
- **Phase 5 — Briefing: framework-first, transfer gaps, regression alerts.**
- **Phase 6 — Frontend: Framework Progress strip + hierarchical Scout Report.**

---

## Phase 1 — Extraction: valence-typed observations

**Goal:** every `Observation` carries `evidence_type` / `recurrence_marker` / `intensity`, extracted where full note context is visible and persisted append-only. Consolidation ignores them for now (still works unchanged).

**Files:**
- Modify: `backend/app/models.py` (add enums + fields + coercion)
- Modify: `backend/app/schema.sql` (observations: 3 columns)
- Modify: `backend/app/sessions.py:117-136` (`_insert_observations`)
- Modify: `backend/prompts/extraction_system.jinja`, `backend/prompts/video_extraction_system.jinja`
- Test: `backend/tests/test_models.py` (new), `backend/tests/test_ingest.py`, `backend/tests/test_sessions_api.py` (or `test_ingest.py` for persistence)

**Interfaces:**
- Produces: `Observation` gains `evidence_type: str` (default `"neutral"`), `recurrence_marker: bool` (default `False`), `intensity: str` (default `"low"`); `models.EVIDENCE_TYPES = ("issue","improvement","reminder","neutral")`, `models.INTENSITIES = ("low","high")`. `parse_observations` unchanged (Pydantic validates the new fields).

### Task 1.1: `Observation` valence fields + coercion

- [ ] **Step 1: Write the failing test** — `backend/tests/test_models.py`

```python
from app.models import Observation, EVIDENCE_TYPES


def test_evidence_fields_default_when_absent():
    o = Observation(stroke="forehand")
    assert o.evidence_type == "neutral"
    assert o.recurrence_marker is False
    assert o.intensity == "low"


def test_evidence_type_coerced_to_known_or_neutral():
    assert Observation(stroke="serve", evidence_type="ISSUE").evidence_type == "issue"
    assert Observation(stroke="serve", evidence_type="banana").evidence_type == "neutral"
    assert set(EVIDENCE_TYPES) == {"issue", "improvement", "reminder", "neutral"}


def test_intensity_and_recurrence_coercion():
    assert Observation(stroke="serve", intensity="HIGH").intensity == "high"
    assert Observation(stroke="serve", intensity="loud").intensity == "low"
    assert Observation(stroke="serve", recurrence_marker="true").recurrence_marker is True
    assert Observation(stroke="serve", recurrence_marker=None).recurrence_marker is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_models.py -v`
Expected: FAIL (`ImportError: EVIDENCE_TYPES` / fields absent).

- [ ] **Step 3: Implement in `backend/app/models.py`**

Add near `DIMENSIONS`/`STROKES`:

```python
EVIDENCE_TYPES = ("issue", "improvement", "reminder", "neutral")
INTENSITIES = ("low", "high")
```

Add fields + validators to `Observation` (after `source_ref`):

```python
    evidence_type: str = "neutral"
    recurrence_marker: bool = False
    intensity: str = "low"

    @field_validator("evidence_type", mode="before")
    @classmethod
    def coerce_evidence_type(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else "neutral"
        return s if s in EVIDENCE_TYPES else "neutral"

    @field_validator("intensity", mode="before")
    @classmethod
    def coerce_intensity(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else "low"
        return s if s in INTENSITIES else "low"

    @field_validator("recurrence_marker", mode="before")
    @classmethod
    def coerce_recurrence(cls, v: object) -> bool:
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes")
        return bool(v)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/test_models.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/models.py backend/tests/test_models.py
git commit -m "feat(memory): valence fields on Observation (evidence_type/recurrence/intensity)"
```

### Task 1.2: persist valence fields (schema + insert)

- [ ] **Step 1: Write the failing test** — add to `backend/tests/test_ingest.py`

```python
from app import sessions
from app.models import Observation


def test_insert_observations_persists_valence(db_conn):
    sid = db_conn.execute(
        "INSERT INTO sessions (source, raw_note) VALUES ('text', 'n')"
    ).lastrowid
    sessions._insert_observations(db_conn, sid, [
        Observation(stroke="backhand", evidence_type="issue",
                    recurrence_marker=True, intensity="high"),
    ])
    row = db_conn.execute(
        "SELECT evidence_type, recurrence_marker, intensity FROM observations WHERE session_id=?",
        (sid,),
    ).fetchone()
    assert row["evidence_type"] == "issue"
    assert row["recurrence_marker"] == 1
    assert row["intensity"] == "high"
```

(If no `db_conn` fixture exists in `test_ingest.py`, reuse the one in `conftest.py` — verify its name during implementation and match it.)

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_ingest.py::test_insert_observations_persists_valence -v`
Expected: FAIL (no such column `evidence_type`).

- [ ] **Step 3: Implement**

In `backend/app/schema.sql`, extend the `observations` table (append after `source_ref`):

```sql
    evidence_type TEXT NOT NULL DEFAULT 'neutral',  -- issue | improvement | reminder | neutral (§3)
    recurrence_marker INTEGER NOT NULL DEFAULT 0,   -- note frames it as a return/regression
    intensity     TEXT NOT NULL DEFAULT 'low'       -- low | high (tone strength)
```

In `backend/app/sessions.py`, update `_insert_observations` columns + row tuple:

```python
    conn.executemany(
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/test_ingest.py -v`
Expected: PASS. Also run the full suite to confirm the migration didn't break existing DB-backed tests: `cd backend && uv run pytest`.

- [ ] **Step 5: Commit**

```bash
git add backend/app/schema.sql backend/app/sessions.py backend/tests/test_ingest.py
git commit -m "feat(memory): persist observation valence fields (schema + insert)"
```

### Task 1.3: extraction prompts emit valence

- [ ] **Step 1: Write the failing test** — add to `backend/tests/test_prompts.py`

```python
from app import qwen


def test_extraction_prompt_documents_valence_fields():
    sys = qwen.render_prompt("extraction_system.jinja", strokes=["forehand", "serve"])
    for key in ("evidence_type", "recurrence_marker", "intensity"):
        assert key in sys
    assert "issue" in sys and "improvement" in sys and "reminder" in sys


def test_video_prompt_documents_valence_fields():
    sys = qwen.render_prompt("video_extraction_system.jinja", strokes=["forehand"])
    assert "evidence_type" in sys
```

(Confirm the existing `test_prompts.py` helper/import style during implementation and match it.)

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_prompts.py -v`
Expected: FAIL (keys absent).

- [ ] **Step 3: Implement — extend both system prompts' element schema + rules**

In `backend/prompts/extraction_system.jinja`, add to each element object and rules:

```
    "evidence_type": one of ["issue","improvement","reminder","neutral"] — is the note
        stating a current fault (issue), a claim it got better (improvement), a coaching
        cue/self-reminder to keep doing something (reminder), or none of these (neutral),
    "recurrence_marker": true only if the note frames this as a return/regression
        (words like 又/回去/反而/老毛病/"again"/"back to"), else false,
    "intensity": "high" if the note stresses it strongly ("最大的坏毛病","严重","气死了"),
        else "low"
```
Add a rule: *"A pure imperative cue with no fault/win language is a `reminder`, not an `issue`."*

Mirror the same three fields into `backend/prompts/video_extraction_system.jinja` (for video, `recurrence_marker` is almost always false; a visible flaw = `issue`, sound technique = `neutral`).

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/test_prompts.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/prompts/extraction_system.jinja backend/prompts/video_extraction_system.jinja backend/tests/test_prompts.py
git commit -m "feat(memory): extraction prompts classify observation valence"
```

### Task 1.4: live sanity (opt-in) + phase close

- [ ] **Step 1:** Extend the existing `@pytest.mark.live` extraction test (in `test_ingest.py`) to assert the returned observations carry a non-empty `evidence_type` for a note with a clear issue (e.g. a line like "核心是散的") → `evidence_type == "issue"`.
- [ ] **Step 2:** Run: `cd backend && uv run pytest -m live -o addopts="" -k extract -v` (spends tokens; opt-in).
- [ ] **Step 3:** Full fast suite green: `cd backend && uv run pytest`.
- [ ] **Step 4: Commit** any test tweak; **STOP for Phase 1 review.**

---

## Phase 2 — Fast loop: the pattern state machine

**Goal:** replace the LLM's `strengthen`/`resolve` judgment with deterministic transitions driven by observation valence. The LLM only *matches* observations to patterns (or proposes new ones); code aggregates evidence per pattern and applies the §5 transition table.

**Files:**
- Modify: `backend/app/schema.sql` (patterns: `improvement_count`, `relapse_count`, `runs_since_last_issue`, `concept_id` nullable; `status` may now hold `resolving`)
- Modify: `backend/app/config.py` (`RESOLVE_IMPROVEMENTS_K=2`, `RESOLVE_SILENT_RUNS_S=2`, `REMINDER_ONLY_DECAY_M=3`)
- Modify: `backend/app/models.py` (`STATUSES = ("active","resolving","resolved","faded")`)
- Modify: `backend/prompts/consolidation_system.jinja` + `consolidation_user.jinja` (new ops contract: `matches` by observation id + `new_patterns` referencing observation ids; drop LLM `resolve`; keep `session_ratings`)
- Modify: `backend/app/consolidate.py` (`parse_ops` → new contract; `_load_observations` also selects `id, evidence_type, recurrence_marker, intensity`; `apply_ops` → state machine)
- Modify: `backend/app/memory.py` (`_pattern_tag` extended: `relapsed`, `resolving`, `reactivated`)
- Test: `backend/tests/test_consolidate.py`, `backend/tests/test_consolidate_api.py`, new `backend/tests/test_state_machine.py`, new `backend/tests/test_replay.py`

**Interfaces:**
- Consumes: `Observation` valence fields (Phase 1); observation rows now expose `id, evidence_type, recurrence_marker, intensity`.
- Produces (ops contract):

```json
{
  "matches":     [{"observation_id": 12, "pattern_id": 3}],
  "new_patterns":[{"statement": "...", "dimension": "backhand", "observation_ids": [14, 15]}],
  "session_ratings": {"backhand": 40}
}
```
- Produces (`apply_ops` diff): `{new, reinforced, improving, resolving, resolved, relapsed, reactivated, fading, faded}` (superset of today's keys; UI banner + `consolidation_runs.ops_json`).

**Task-level breakdown (bite-sized steps finalized at phase start):**

1. **Schema + config + `STATUSES`** — add pattern columns & gates; test `init_db` migrates an old DB (add columns) and a new pattern round-trips with the counter defaults.
2. **`parse_ops` new contract** — parse `matches` (drop unknown observation/pattern ids), `new_patterns` with `observation_ids`, `session_ratings` (unchanged clamp). Tests mirror the existing `parse_ops` battery (fenced, missing keys → empty, unknown ids dropped, garbage → `ConsolidationError`).
3. **Evidence reduction helper** (`memory.py`, pure) — `reduce_evidence(observations) -> (dominant_type, recurrence, intensity)` with priority `issue > improvement > reminder > neutral`; unit-tested on mixed inputs.
4. **`apply_ops` state machine** (`consolidate.py`) — for each touched pattern, gather matched observations' evidence, reduce, apply the §5.3 transition (with `K`/`S`/`M` gates + `runs_since_last_issue`, `improvement_count`, `relapse_count`); untouched actives decay unless reminder-held; new_patterns seed status from their observations' dominant type. Order: strengthen/reinforce → new → improvement transitions → decay untouched → relapse/reactivate reopen → scores. Unit tests: **one per transition-table cell** in `test_state_machine.py` (real SQLite, no mocks).
5. **`_load_observations` + consolidation prompt** — include valence fields in the model input; prompt instructs "match each observation to a pattern or propose a new one; do NOT judge resolved/relapsed — that is derived from the evidence types shown."
6. **`_pattern_tag`** — extend to surface `relapsed` / `resolving` / `reactivated` (order: resolved → faded → relapsed → resolving → fading → reinforced → new).
7. **Corpus replay (`test_replay.py`)** — replay `data/seed_sessions.jsonl` with a **recorded** (fixture) evidence-typed observation set (no live LLM), assert the two ground-truth arcs: `core_engagement` ends `active`+`fading` (never hard-resolved); `shoulder_stability` shows a `relapsed` event at the lesson-47 analogue. Use this to tune `K`/`S`/`M`; pin the tuned constants with the demo-number regressions (as the Day-2 spec did).
8. Full suite green; **STOP for Phase 2 review.**

---

## Phase 3 — Slow loop: concept consolidation + provenance

**Goal:** cluster patterns into emergent concepts docked to the 5 fixed frameworks, on a slow cadence, preserving concept identity and logging every run.

**Files:**
- Modify: `backend/app/schema.sql` (`concepts`, `concept_runs` tables; `meta.concept_cursor`)
- Modify: `backend/app/models.py` (`FRAMEWORKS = ("trunk_stability","kinetic_chain","footwork_positioning","contact_timing","serve_mechanics")`)
- Modify: `backend/app/config.py` (`CONCEPT_CADENCE_N=5`, `CONCEPT_UNCLUSTERED_MIN=3`, `CONCEPT_NEW_MIN_MEMBERS=2`)
- Create: `backend/prompts/concept_system.jinja`, `backend/prompts/concept_user.jinja` (role-based clustering; ops = `assign` + `new_concept`, framework ∈ the 5)
- Modify: `backend/app/consolidate.py` (`parse_concept_ops`, `apply_concept_ops`, `run_concept_consolidation`; reuse `_get_cursor`/`_set_cursor` with `concept_cursor`, `_log_run` pattern → `concept_runs`; noisy-OR strength; inertia rules)
- Modify: `backend/app/memory.py` (`list_concepts`, concept grouping in `list_patterns`; pure `noisy_or(strengths)`)
- Modify: `backend/app/main.py` (`POST /api/concepts/consolidate`)
- Test: new `backend/tests/test_concepts.py`, `backend/tests/test_concepts_api.py`

**Interfaces:**
- Consumes: patterns (with `concept_id` from Phase 2 schema), `Observation` context.
- Produces (concept ops): `{"assign":[{"pattern_id":1,"concept_id":2}], "new_concept":[{"label":"core_engagement","framework":"trunk_stability","pattern_ids":[1,4]}]}`.
- Produces: `run_concept_consolidation(conn) -> {run_id, status, diff:{assigned, created}}`; trigger = OR(`sessions since last ≥ CONCEPT_CADENCE_N`, `unclustered active patterns ≥ CONCEPT_UNCLUSTERED_MIN`).
- Produces: `memory.noisy_or(strengths: list[float]) -> float` = `1 - Π(1 - s)`; `memory.list_concepts(conn) -> [{id,label,framework,strength,valence_state,status,members:[pattern_id]}]`.

**Task-level breakdown:**
1. Schema (concepts, concept_runs, concept_cursor) + `FRAMEWORKS` + config; migration test.
2. `noisy_or` pure fn + test (empty → 0; `[0.5,0.5]` → 0.75; single → itself).
3. `parse_concept_ops` (framework coerced to the 5; drop unknown pattern ids; `new_concept` needs ≥1 member) + tests.
4. `apply_concept_ops` (assign sets `pattern.concept_id`; new_concept inserts + assigns members; recompute each touched concept's `strength=noisy_or(members)` + derive `valence_state`/`status` from member L2 states) + tests (assign-stickiness: an already-assigned pattern not moved without margin; new-concept threshold).
5. `run_concept_consolidation` (trigger OR-condition; gather unclustered active patterns + existing concepts; `propose_concept_ops` → parse → apply → `concept_runs` log → advance `concept_cursor`; failure-safe) + `test_concepts.py` incl. **`concept_runs` replay reproduces the graph**.
6. `list_concepts` + `list_patterns` grouping + `POST /api/concepts/consolidate` + API test.
7. Full suite green; **STOP for Phase 3 review.**

---

## Phase 4 — Dual-axis scoring: framework health + root-cause focus

**Goal:** derive framework health from concept states (no new LLM rating), snapshot its trend, and redefine focus as the heaviest-burden framework. Stroke axis untouched.

**Files:**
- Modify: `backend/app/schema.sql` (`framework_score_history`)
- Modify: `backend/app/config.py` (`FRAMEWORK_HEALTH_BASELINE=60`)
- Modify: `backend/app/memory.py` (`framework_health(conn) -> {framework: {health, band, trend}}`; `current_focus` → root-cause over frameworks; pure `_framework_contrib(concept) -> float`)
- Modify: `backend/app/consolidate.py` (`run_concept_consolidation` snapshots health into `framework_score_history` at run end)
- Modify: `backend/app/main.py` (`GET /api/frameworks`)
- Test: `backend/tests/test_frameworks.py`, extend `test_consolidate_api.py`

**Interfaces:**
- Produces: `memory.framework_health(conn)` — health = `clamp(BASELINE + Σ contrib, 0, 100)`, `contrib`: active weakness `-strength` (relapsed extra `-0.1`), resolving `-0.5·strength`, resolved `+0.5`, faded `+0.1`; `band ∈ {weakness,improving,consolidated,regressed}`; `trend` = latest − previous from `framework_score_history`.
- Produces: `current_focus(conn) -> str | None` = framework with the heaviest active-weakness burden not already `resolving` (deterministic; `None` if none).
- Produces: `GET /api/frameworks -> {frameworks:[{framework, health, band, trend, concepts:[...]}]}`.

**Task-level breakdown:** (1) `framework_score_history` schema; (2) `_framework_contrib` + `framework_health` pure fns + tests (monotonic as concepts resolve); (3) `current_focus` root-cause rewrite + tests (keep the six-dimension stroke scores exactly as-is); (4) snapshot on slow run + trend test; (5) `GET /api/frameworks` + API test; (6) full suite green; **STOP for Phase 4 review.**

---

## Phase 5 — Briefing: framework-first, transfer gaps, regression alerts

**Goal:** re-tier the ~2k-token briefing packet around frameworks: headline limiter → cross-stroke transfer gap → regression alerts → wins → stroke-score support.

**Files:**
- Modify: `backend/app/briefing.py` (`assemble_context` framework-first; add transfer-gap + relapse sections)
- Modify: `backend/prompts/briefing_system.jinja`, `briefing_user.jinja` (consume the new packet shape)
- Test: `backend/tests/test_briefing.py`, `test_briefing_api.py`

**Interfaces:**
- Consumes: `memory.framework_health`, `memory.list_concepts`, `list_patterns` (grouped), `get_scores`.
- Produces: `assemble_context(conn) -> {frameworks:[...ranked by burden], transfer_gaps:[{element, per_stroke_states}], regressions:[{concept, since}], wins:[concept], scores:{...}}`; token budget unchanged (~2k), still traceable via `briefings.context_json`.

**Task-level breakdown:** (1) `assemble_context` framework-first assembly + unit tests (thin memory → generic packet; rich memory → framework headline + a transfer-gap entry + a regression entry); (2) prompts consume new shape; (3) `generate_briefing` unchanged seam, updated grounding chips; (4) API tests (post/get/null/thin-vs-rich); (5) one `-m live` e2e; (6) full suite green; **STOP for Phase 5 review.**

---

## Phase 6 — Frontend: Framework Progress strip + hierarchical Scout Report

**Goal:** make the self-evolving memory visible — stroke radar stays the hero; add a Framework Progress strip and turn the Scout Report into a framework ▸ concept ▸ pattern tree with `relapsed`/`resolving` badges.

**Files:**
- Modify: `frontend/src/types.ts` (framework + concept types; new pattern tags)
- Create: `frontend/src/components/FrameworkProgress.tsx`
- Modify: `frontend/src/components/ScoutReport.tsx` (hierarchical tree + new badges), `Dashboard.tsx` (mount the strip), `App.tsx` (fetch `/api/frameworks`; trigger `/api/concepts/consolidate` after a session)
- Test: build check `cd frontend && npm run build`; contract check against `GET /api/frameworks`.

**Task-level breakdown:** (1) types for `/api/frameworks` + grouped patterns; (2) `FrameworkProgress` (5 rows: band chip + trend arrow + expandable concepts) matching the warm-paper aesthetic; (3) Scout Report tree + `relapsed`/`resolving` badges reusing existing tag styles; (4) `App.tsx` wires the new fetch + post-session concept consolidation; (5) `npm run build` clean + stack smoke (GET contracts match); **STOP for Phase 6 review.**

---

## Deferred (future work — do NOT implement in v1)

- **Concept `merge` / `split` ops** (spec §6.2/§14): merge into the incumbent id; split retains the trunk id; merged-away concepts kept with a `merged_into` pointer, never deleted. Highest-risk structural ops; v1 ships `assign` + `new_concept`, already a complete self-evolving loop.
- **Positive-polarity patterns** (model acquired strengths explicitly, not only resolved weaknesses).
- **Intensity-weighted strength boost** (`intensity=high` moves strength more than `low`).
- **Multi-user framework validation** (confirm the 5 fixed frameworks generalize beyond this player/coach).

## Self-review

**Spec coverage:** §3 → Phase 1. §4 → Phase 3 (frameworks/concepts) + models `FRAMEWORKS`. §5 → Phase 2. §6 → Phase 3. §7 → Phase 4. §8 → Phase 5. §9 → Phase 6. §10 schema deltas → distributed across the phase that first needs each table/column. §11 config → Phases 2/3/4. §12 validation → Phase 2 Task 7 (replay) + regression pins. §13 migration → automatic via `db._add_missing_columns` (Global Constraints). §14 deferred → Deferred section. §16 rubric → narrative, no code.

**Placeholder scan:** later phases use task/interface/test-level specs (concrete files, signatures, test scenarios), not "TBD"; bite-sized code for those is authored at each phase's start per the review-gate workflow — called out explicitly, not hidden.

**Type consistency:** ops contracts, `EVIDENCE_TYPES`/`FRAMEWORKS`/`STATUSES`, `noisy_or`, `framework_health`, `current_focus`, and the diff-key superset are named identically across the phases that produce and consume them.
