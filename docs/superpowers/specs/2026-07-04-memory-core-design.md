# Rally — Day 2: Memory Core (design)

**Date:** 2026-07-04 · **Day:** 2 (memory core, the biggest day) · **Status:** approved, ready for plan

## 1. Goal

Turn the append-only episodic store (Day 1: `sessions` + `observations`) into an evolving
**semantic memory** (Tier 2 `patterns`) and **derived state** (Tier 3 `dimension_scores`),
via a cursor-based consolidation loop that the LLM *proposes* and code *applies*. Success =
**multiple sessions produce evolving patterns + scores**, and the "Rally updated its notes"
diff is visible after each session.

Out of scope (later days): embeddings / cosine recall / briefing (Day 3); Scouting Report
cards, radar, streak (Day 4); video (Day 5).

## 2. Nanobot lineage (what we borrow / skip)

Borrowed (PLAN §9): **cursor-based consolidation** (`.dream_cursor` → `meta.consolidation_cursor`),
**append-only truth + derived views** (episodes immutable; patterns/scores recomputable),
**consolidation as a constrained reflection job** (Dream proposes strict ops; code applies the
math), **raw-fallback on failure** (never lose/corrupt state), **observability** (every run
logged → the timeline UI).

Deliberately **not** borrowed (over-engineering for a request/response pipeline): GitStore/dulwich
versioning, token-budget/boundary machinery, idle-session compaction, embeddings (Day 3).

## 3. Architecture — modules

Mirrors the Day-1 split (`ingest.py` = LLM boundary, `sessions.py` = episodic DB):

| Module | Responsibility | LLM? | Testable without mocks? |
|---|---|---|---|
| `app/memory.py` | Tier 2/3 data access + **all strength/score math**: `apply_ops`, pattern insert/strengthen/decay/resolve, EWMA, `list_patterns`, `get_scores`, `current_focus` | No | ✅ pure code + real SQLite |
| `app/consolidate.py` | LLM boundary + orchestration: `CONSOLIDATION_SYSTEM`, `propose_ops`, `parse_ops`, `run_consolidation` | Yes (`qwen.chat`) | mock at `qwen.chat` seam only |

Rationale: the must-be-correct decay/EWMA math lives in `memory.py` with **zero LLM**, unit-
testable directly; `consolidate.py` stays thin. The schema (patterns, dimension_scores,
score_history, consolidation_runs, meta.consolidation_cursor) already exists from Day 0 — **no
schema change**.

## 4. Consolidation flow — `consolidate.run_consolidation(conn) -> dict`

```
read cursor (meta.consolidation_cursor)
gather sessions with id > cursor AND status='ingested', + their observations
gather current patterns (status IN active, faded; resolved excluded)
cursor_start = cursor ; cursor_end = max(new session id)   # if none: no-op, empty diff
ops = propose_ops(observations, patterns)        # the one Qwen call — may raise
memory.apply_ops(conn, ops, session_ids, cursor_end)   # pure code, all DB writes
log consolidation_runs(cursor_start, cursor_end, ops_as_applied, status='ok')
advance meta.consolidation_cursor = cursor_end
return diff {new, reinforced, decayed, faded, resolved}
```

**No new sessions → no-op**: empty diff, no decay. Decay is tied to sessions, not wall-clock
(matches "runs once per ingested session"). Sessions with `status='failed'` (Day-1 raw-fallback)
carry no observations; the cursor still advances past them so they're never reprocessed.

**Failure handling (raw-fallback discipline):** if `propose_ops`/`parse_ops` raises,
`run_consolidation` **catches it**, logs a `consolidation_runs` row with `status='failed'` +
`error`, and **does not advance the cursor and does not touch patterns/scores** — safely
retryable, no half-applied decay. Returns an empty diff with `status='failed'`. Same shape as
`sessions.log_session`'s try/except.

**Atomicity:** all writes happen on the one request-scoped connection; `get_db` commits on clean
return and the connection is closed (rollback) on an unhandled exception. `run_consolidation`
therefore catches the LLM error *itself* so the failed-run row is committed rather than rolled back.

## 5. LLM ops contract

**Input to the model** (built in `consolidate.py`): new observations grouped by session
(stroke · situation · outcome · error_pattern · played_at), plus current patterns as
`{id, statement, dimension, strength, status}` (active + faded).

**Output — strict JSON, exactly PLAN §4.1:**

```json
{
  "new_patterns":    [{"statement": "Backhand slice floats long when stretched deep", "dimension": "backhand"}],
  "strengthen":      [3, 7],
  "resolve":         [{"pattern_id": 5, "evidence": "served consistently this session"}],
  "session_ratings": {"backhand": 40, "serve": 75}
}
```

`parse_ops(raw) -> dict` reuses the Day-1 robustness playbook (strip ```` ```json ```` fences,
`json.loads`, unwrap a wrapping object if present):

- missing top-level keys → default to empty (`[]` / `{}`)
- `new_patterns`: keep items with a non-empty `statement`; dimension coerced to one of
  `STROKES` else `general` (reuse the `models.py` coercion idea)
- `strengthen`: ints; **drop ids not in the current-pattern set**
- `resolve`: `{pattern_id:int, evidence:str}`; drop unknown ids
- `session_ratings`: keep only the six scored `DIMENSIONS` (drop `general`); clamp each to 0–100
- unparseable / not a dict → raise `ConsolidationError` (caught by `run_consolidation`)

The prompt instructs: propose ops only, no prose; strengthen an existing pattern instead of
creating a near-duplicate; rate only dimensions this session gives evidence for; any input
language, statements written in English. Dedup is delegated to the prompt (nanobot philosophy),
not code.

## 6. Deterministic `memory.apply_ops` — order matters

Applied in this exact order so decay can't hit brand-new or just-reinforced patterns. Constants
from `config.py` (§7):

1. **strengthen** — for each valid `pattern_id`: `strength += STRENGTHEN_BOOST × (1 − strength)`;
   `reinforced_count += 1`; `last_reinforced_at = now`; append the session id(s) to
   `evidence_json`; if `status='faded'` → `active` (reactivate). Mark id as **touched**.
2. **new_patterns** — insert each: `strength = NEW_PATTERN_STRENGTH (0.5)`, `status='active'`,
   `reinforced_count = 1`, `evidence_json = [session ids]`, `dimension`. Mark as **touched**.
3. **decay** — every `active` pattern **not touched** this run → `strength ×= DECAY_FACTOR`;
   then if `strength < FADE_FLOOR` → `status='faded'`. (`faded` count = patterns that crossed
   the floor **this run** — this is the banner's "fading" number.)
4. **resolve** — for each valid id → `status='resolved'` (applied last; wins over decay).
5. **scores (Tier 3, no LLM)** — for each dimension in `session_ratings`:
   `score ← EWMA_ALPHA × rating + (1 − EWMA_ALPHA) × score`; UPDATE `dimension_scores`; append a
   `score_history` row (session_id = cursor_end).

Computed on read (not stored): **overall** = mean of the six dimension scores; **current focus**
= lowest-scoring dimension that has an `active` pattern with `strength ≥ FOCUS_MIN_STRENGTH`
(deterministic; `None` if no dimension qualifies).

Returns the diff dict `{new, reinforced, decayed, faded, resolved}` (counts), which becomes both
the `consolidation_runs.ops_json` payload and the API/banner diff.

**Demo-number regressions (from PLAN §4.1), encoded as tests:**
- never-reinforced pattern fades in ~5 runs: 0.5 → 0.425 → 0.361 → 0.307 → 0.261 → 0.222 (`< 0.25` → faded)
- 3× reinforced: 0.5 → 0.65 → 0.755 → 0.829 ≈ **0.83**
- EWMA start 50, rating 40 → `0.35×40 + 0.65×50 = 46.5`

## 7. Config — one block in `config.py`

```python
# --- Consolidation / decay (PLAN.md §4.1) — one tunable block ---
DECAY_FACTOR = 0.85         # active, unreinforced patterns per run
STRENGTHEN_BOOST = 0.3      # strength += BOOST × (1 − strength)
FADE_FLOOR = 0.25           # strength below this → status 'faded'
NEW_PATTERN_STRENGTH = 0.5  # a fresh pattern's starting strength
EWMA_ALPHA = 0.35           # score ← ALPHA × rating + (1 − ALPHA) × score
FOCUS_MIN_STRENGTH = 0.6    # focus = lowest score with an active pattern ≥ this
```

Consolidation uses the configured `QWEN_CHAT_MODEL` (`qwen3.7-plus`), same as ingest — not the
stale `qwen-plus` in PLAN §5's prose.

## 8. API endpoints (in `main.py`)

- `POST /api/consolidate` → `run_consolidation(conn)`; returns
  `{run_id, cursor_start, cursor_end, status, diff:{new,reinforced,decayed,faded,resolved}}`.
  Idempotent; no new sessions → `diff` all-zero.
- `GET /api/patterns` → Scouting Report data: `active` + `resolved` patterns
  (`faded` hidden unless `?include_faded=1`), each with `statement, dimension, strength,
  reinforced_count, evidence` (session-id count), `status, last_reinforced_at`. Ordered by
  strength desc.
- `GET /api/scores` → `{dimensions:[{dimension, score}], overall, focus}`.

(`/api/patterns` + `/api/scores` also feed the Day-4 dashboard, but they're trivial reads and the
only way to *observe* the memory core — kept in Day 2 to verify the loop.)

## 9. Frontend — minimal diff banner (`App.tsx`)

After a successful `POST /api/sessions`, call `POST /api/consolidate`, then render a transient
one-liner above/within the journal:

> **Rally updated its notes:** 2 new · 1 reinforced · 1 fading · ✓ 1 improved

Zero changes → a subtle "no new patterns yet." No new screens; Scouting Report / radar / streak
remain Day 4.

## 10. Seed replay — curated subset (`scripts/seed.py`)

Add a curated mode: for each of ~8–12 hand-picked lessons, `POST /api/sessions` **then**
`POST /api/consolidate` (per-session, so memory evolves incrementally and `consolidation_runs`
gets one row per session = the demo timeline). Selection = a lesson-id allowlist chosen to show
one weakness arc (appears → reinforced → improves) across 2–3 dimensions; exact ids finalized by
reading `data/seed_sessions.jsonl` during implementation. Existing `--limit/--start` behavior for
the full corpus stays.

## 11. Testing (TDD; mock only at the `qwen.chat` seam)

**`tests/test_consolidate.py`**
- `parse_ops`: valid JSON, fenced JSON, wrapping-object unwrap, missing keys → empty defaults,
  unknown dimension → `general`, `strengthen`/`resolve` ids not in current set → dropped,
  `session_ratings` drops `general` + clamps 0–100, garbage/non-dict → `ConsolidationError`.
- `memory.apply_ops` (pure, no mocks, real SQLite): new pattern → 0.5/active; strengthen →
  0.5→0.65 + `reinforced_count++` + evidence appended + `faded→active` reactivation; decay →
  untouched active ×0.85, new/strengthened excluded; fade floor → crosses to `faded`; resolve →
  `resolved`; EWMA 50 + rating 40 → 46.5; overall = mean; focus rule (incl. `None`); the three
  PLAN demo-number regressions.

**`tests/test_consolidate_api.py`** (fake `qwen.chat` returning ops JSON)
- add session → `POST /api/consolidate` → patterns + scores + non-zero diff; cursor advanced.
- re-`consolidate` with no new sessions → all-zero diff, cursor unchanged.
- LLM failure → `consolidation_runs.status='failed'`, cursor **not** advanced, patterns/scores
  untouched, endpoint still 200 with a failed diff.
- `GET /api/patterns` hides `faded` by default, shows with `?include_faded=1`; `GET /api/scores`
  returns six dims + overall + focus.
- one `@pytest.mark.live` end-to-end (real Qwen): two sessions on the same weakness → a pattern
  that strengthens across runs.

Run: `cd backend && uv run pytest` (fast, LLM faked) · `uv run pytest -m live -o addopts=""` (+ live).

## 12. Risks / notes

- **Prompt quality drives memory quality** (nanobot caveat: dedup/resolve are prompt-following,
  no code-level dedup). Mitigation: tight ops prompt + the strict `parse_ops` contract + the
  demo-number regression tests pinning the mechanical half.
- **Token budget** ($40 voucher): each consolidation = one `qwen3.7-plus` call
  (`enable_thinking=False`). Curated ~8–12-session replay ≈ ≤24 calls total (ingest +
  consolidate). Cursor guarantees we never re-consolidate unchanged history.
- **Overall/focus computed on read** (not persisted) → always consistent with current scores,
  nothing to migrate.
