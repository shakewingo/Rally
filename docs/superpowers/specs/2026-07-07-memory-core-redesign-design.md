# Rally — Memory Core Redesign: valence-typed evidence, a framework axis, and two-timescale consolidation (design)

**Date:** 2026-07-07 · **Status:** approved (L0–L4 locked in brainstorming), ready for plan

## 1. Goal & motivation

The current memory core (`ingest → consolidate → patterns → scores → briefing`) works, but three
weaknesses cap how *accurate* and how *coach-like* it can get. This redesign fixes all three
without breaking the append-only / derived-views discipline the core is built on.

**Problem 1 — valence leaks before consolidation, so `strengthen` and `resolve` get confused.**
The extraction schema (`Observation = {stroke, situation, outcome, error_pattern, confidence}`)
carries no signal for *what kind of evidence* a note line is. Our real corpus (`data/demo.text`,
67 coaching notes) is ~90% **coaching cues / self-reminders** in the imperative ("转体转体转体",
"核心始终收紧"), not the **outcome reports** the schema was designed around ("slice sailed long").
A cue is ambiguous: it can mean "this is broken", "just reminding myself", or "I finally fixed
it". By the time consolidation sees a terse `[serve] error=左肩掉`, the valence is gone and the LLM
must re-guess it — the root cause of strengthened↔resolved confusion. **Fix: classify valence at
extraction, where the full sentence and surrounding context are still visible.**

**Problem 2 — a flat pattern list fragments over a long history.** "核心是散的 / 核心始终收紧 /
核心保持收紧" are one concept (`core_engagement`) phrased three ways; across 67 sessions this
becomes either many near-duplicate patterns (memory bloat) or one lucky strengthen-merge. Neither
is principled, and it buries the strongest real signal in the corpus: **left shoulder + core
stability recur across forehand, backhand, and serve** — a cross-cutting *framework* the player
even names themselves ("网球之道：除了核心，左肩是最重要的", lesson 58). **Fix: a self-evolving
concept/framework layer above patterns.**

**Problem 3 — the memory can't see regression.** The corpus contains textbook relapses (lesson 46
"找到平衡感" → lesson 47 "左肩左脚又不稳啦…又回去啦"; lesson 44 "打墙多天动作反而变形了"). A memory
that says "you'd fixed this, but it came back on session X" is far more convincing than a plain
strengthen/resolve. **Fix: a valence-driven state machine with an explicit relapse transition.**

**Success =** (a) strengthen/resolve decisions become traceable to a typed evidence stream, not a
re-guess; (b) the Scout Report shows a growing framework tree, not a flat list; (c) the briefing
reasons at the framework level with cross-stroke transfer insight and regression alerts; (d) a
replay of the 67-session corpus reproduces the two hand-traced arcs (§12).

## 2. Design overview — two axes, three tiers, two timescales

```
Two axes (every pattern carries both tags):
  A. Stroke axis   (kept, universal):  forehand · backhand · slice · volley · serve · competition
  B. Framework axis (new, self-evolving): framework (fixed 5) ← concept (emergent) ← pattern

Three memory tiers:
  T1 Episodic    sessions + observations         append-only truth; observations gain valence fields
  T2 Semantic-fine   patterns                    + concept_id, valence-driven status, counters
  T2.5 Semantic-coarse  concepts                 emergent, docked to a fixed framework
  T3 Derived     stroke scores + framework health + focus + streak + briefing packet

Two timescales:
  Fast (every session):  extract(+valence) → propose_ops → state-machine apply     [§3, §5]
  Slow (every N=5 sessions OR ≥3 unclustered active patterns):  concept clustering  [§6]
```

The fast loop is today's per-session consolidation, upgraded. The slow loop is a **second
constrained reflection job at a longer timescale** — the "systems consolidation" analogue to the
fast loop's "synaptic encoding" (and to nanobot's Dream). It never introduces multi-agent
orchestration: both loops are single Qwen calls that *propose strict ops*; code applies all math.

The mental model for the framework axis is the player's own word: **框架 (framework)** — the
structural foundation that transfers across strokes. It is deliberately the intersection of the
two axes: a framework element (core, shoulder stability) shows up in many strokes, which is exactly
what makes it a framework rather than a stroke-local detail.

## 3. Extraction layer — valence-typed observations

`Observation` (in `models.py`) gains three fields; ingestion (`ingest.py`, text + video prompts)
must populate them. Everything downstream stays modality-agnostic.

| Field | Type | Meaning |
|---|---|---|
| `evidence_type` | `issue \| reminder \| improvement \| neutral` | the *nature* of this line |
| `recurrence_marker` | bool | text frames it as a return/regression ("又 / 回去 / 反而变形 / 老毛病") |
| `intensity` | `low \| high` | tone strength ("最大的坏毛病", "严重", "气死了" → high); default `low` |

Design rule: **extraction reports what the text says; it never decides state.** In particular
`recurrence_marker` records the *wording*; whether that is a true relapse is decided by the state
machine (§5), which alone knows the pattern's history. `evidence_type` is coerced to the enum with
a `neutral` fallback (same defensive style as the existing stroke coercion).

## 4. Framework axis — fixed frameworks, emergent concepts

**Fixed top tier — 5 biomechanical frameworks** (universal, coach-agnostic, stable enough to hang
health on). Mental/tactical is *not* here — it stays on the stroke axis as the existing
`competition` dimension (it is sparse in the corpus and semantically a context, not a mechanism):

| Framework (fixed) | Emergent concepts it collects (from our corpus) |
|---|---|
| `trunk_stability` 躯干稳定 | core_engagement, posture, scapular_set |
| `kinetic_chain` 动力链 | rotation_first, takeback, shoulder_drive, follow_through |
| `footwork_positioning` 步伐与站位 | weight_transfer, left_foot_plant, split_step, recovery |
| `contact_timing` 触球与时机 | ball_tracking, contact_point, rhythm |
| `serve_mechanics` 发球机制 | toss, jump, hip_drive, arm_extension, serve_left_shoulder |

**Middle tier — concepts are emergent and per-user.** My notes grow `core_engagement`; another
user's grow `grip_pressure`. Each new concept **must dock into one fixed framework** (bounded
emergence: free to appear, cannot drift because it is anchored). The fixed frameworks generalize;
the emergent concepts personalize.

**Clustering is by functional role, not surface keyword.** The corpus proves this: "左肩" plays
three roles and must split into three concepts across three frameworks —
`shoulder_stability` (→ trunk_stability, "架住不掉"), `shoulder_led_rotation` (→ kinetic_chain,
"左肩为轴"), `serve_left_shoulder` (→ serve_mechanics, "发球左肩顶"). Embedding similarity proposes
candidate clusters; the LLM splits/assigns by role using situation + valence; code applies. This is
the one place the LLM is genuinely irreplaceable.

**Framework docking is per-user and allowed to be fuzzy** — `hip_drive` docks to `serve_mechanics`
for this player (it only appears on serve) but could dock to `kinetic_chain` for a player who
drives hips on groundstrokes. This is why frameworks cannot hardcode their concepts.

**Dual-tag handles stroke-specific mechanics for free**: "反手贴身拉拍" lives at
`(stroke=backhand, concept=takeback → kinetic_chain)` — the concept captures the transferable
principle, the stroke tag captures where it manifested.

## 5. Fast loop — the pattern state machine

Patterns are **weakness/focus-centric** (as today); a `resolved` pattern *is* an acquired ability
("surfaces as a win, not a deletion"). No separate positive polarity in v1 (§14).

### 5.1 States

- **Durable `status` ∈ {active, resolving, resolved, faded}** — only `resolving` is new
  (accumulating improvement evidence, not yet confirmed fixed).
- **Per-run `last_change` ∈ {new, reinforced, fading, improving, resolved, relapsed, reactivated}**
  — powers the diff banner + Scout Report tags.
- **Counters:** `reinforced_count, improvement_count, relapse_count, runs_since_last_issue`.

`resolving` is a *lane* (persists across runs); `improving` is the *event* stamped only on a run
that actually received improvement evidence. A pattern can be `status=resolving` with a
`last_change ≠ improving` on a run where it merely held.

**Relapse is an annotation, not a status.** A relapsed pattern behaves like `active`, so:
`status=active` + `last_change=relapsed` + `relapse_count++`. Distinguish two revivals:
`faded → issue` = `reactivated` (dormant noise returned); `resolved → issue` **or** any
`recurrence_marker` = `relapsed` (a fix regressed — heavier, demo-worthy).

### 5.2 The reminder rule (resolves the core ambiguity)

Evidence gating priority within a run: **issue > improvement > reminder > neutral** (issue
dominates; conservative and safe).

- `issue` is the only signal that grows strength and blocks promotion to `resolved`.
- `reminder` **holds** a pattern active (concern still live) but only sustains, never boosts
  strength — and it exempts that run from decay.
- Long-run behavior: if `runs_since_last_issue ≥ M` **and** only reminders/neutral have arrived
  since, apply decay (`× DECAY_FACTOR`, same as an untouched active) — the skill is becoming
  maintenance/automatic. This makes "explicit issue → later only reminders → gradually fading" an
  *emergent* result, not a hardcoded rule.

### 5.3 Transition table (current status × this-run evidence)

`absent` = pattern not mentioned this run.

| current \ evidence | issue | improvement | reminder | neutral | absent |
|---|---|---|---|---|---|
| **(none)** | new active `new`, s=0.5 | (rare) seed `resolved` | new active `new` | new active `new` | — |
| **active** | active `reinforced`, s↑; if was resolved → `relapsed` | resolving `improving`, improvement_count=1 | active `reinforced` (hold only); >M runs no issue → `fading` | active (hold) | active `fading`, s×0.85; <floor → faded |
| **resolving** | active `reinforced` (improvement interrupted; stumble, not relapse unless already resolved) | resolved if improvement_count ≥ K and silent S met, else resolving `improving` | resolving (hold) | resolving (hold) | after S runs no issue → resolved; else slow decay |
| **resolved** | active `relapsed`, relapse_count++ | resolved (hold, extra confirmation) | resolved (hold, maintenance) | resolved (hold) | resolved (**does not decay**) |
| **faded** | active `reactivated`; with recurrence_marker → `relapsed` | active → resolving `improving` | active `reactivated` | faded (hold) | faded (hold) |

### 5.4 Gates & constants (tuned by the §12 dry-run)

`K` = improvements to confirm resolved (default 2) · `S` = silent runs (no issue) to confirm
resolved (default 2) · `M` = reminder-only runs before gentle decay (default 3) · relapse fires on
**any** issue against a resolved pattern (no threshold — catch regressions fast). Existing
`DECAY_FACTOR 0.85 / STRENGTHEN_BOOST 0.3 / FADE_FLOOR 0.25 / NEW_PATTERN_STRENGTH 0.5` stay.

Order of application (extends today's touched-set discipline so new/strengthened/improving patterns
never decay the same run): strengthen/reinforce → new → improvement transitions → decay on
untouched actives → relapse/reactivate reopens → scores.

## 6. Slow loop — concept consolidation & provenance

A second constrained reflection job, on the framework axis. **Trigger = OR(every N=5 sessions,
≥3 unclustered active patterns).** v1 ops are **`assign` + `new_concept` only**; `merge`/`split`
are designed but deferred (§14).

### 6.1 Two structures: live view + append-only ledger (mirrors patterns + consolidation_runs)

- **Live view:** `concepts` table (`id` stable forever, `label`, `framework`, `strength`,
  `valence_state`, `status`, `last_change`) + `pattern.concept_id` (current membership).
- **Ledger:** `concept_runs` (append-only) logs each slow run's `ops_json`. Replaying all
  `concept_runs` from empty reproduces the concept graph → auditable, replayable, zero loss.

### 6.2 Ops (LLM proposes; code applies), biased for inertia

- `assign {pattern_id, concept_id}` — attach a new/unclustered pattern to an existing concept
  (most common, cheapest, preserves identity).
- `new_concept {label, framework, pattern_ids}` — only when a candidate cluster fits no existing
  concept and has ≥ N members (default N=2). `framework` must be one of the 5 fixed values.

**Inertia rules (so "prefer to preserve" is mechanical):** (1) an already-assigned pattern is not
moved unless the LLM gives a reason *and* the new concept's similarity margin exceeds τ; (2) new
concepts require the ≥N-member threshold. Because assign is sticky and new_concept is gated, most
slow runs just assign freshly created patterns → the graph grows calmly, rarely restructures.

### 6.3 Concept-level derivations (no new LLM output)

- `strength` = noisy-OR of member pattern strengths: `1 − Π(1 − sᵢ)` over members. Many
  cross-stroke mentions of one mechanism combine into a strong concept — the intuition we want.
- `status` / `valence_state ∈ {weakness, improving, consolidated, regressed}` derived from members'
  L2 states (any member active-with-recent-issue → weakness; a relapsed member → regressed; all
  resolved/faded → consolidated).

**The slow loop only changes structure (grouping); it never touches pattern status/valence** (that
is the fast loop's job). Responsibilities stay orthogonal.

**Re-derivability:** patterns are truth; concepts are a derived view. A better clustering prompt
later can wipe `concepts` + `pattern.concept_id` and re-derive from patterns with zero loss — the
append-only story, now at a third level.

## 7. Derived state — dual-axis scoring

The two axes measure different things, so they are **not** merged into one number or one chart.

**Stroke axis — unchanged.** `dimension_scores` EWMA from `session_ratings`, radar. The
"performance report card." No change to today's math or the six dimensions.

**Framework axis — health derived 100% from concept states (no new LLM rating).** Each concept
contributes a signed health delta by its L2 state: `active` weakness pulls down ∝ strength
(relapsed adds a penalty); `resolving` pulls down at half weight; `resolved` credits up; `faded`
≈ neutral. `framework_health = clamp(baseline 60 + Σ contributions, 0, 100)`. Coefficients are a
§12 dry-run tuning target. Snapshot into `framework_score_history` at each slow run for the trend.

**Focus becomes root-cause, not symptom.** Today: lowest-scoring stroke with a strong active
pattern. New: **the framework carrying the heaviest active-weakness burden that is not yet
`resolving`.** The briefing can then say "focus is trunk_stability — core + shoulder are your most
entrenched active weaknesses, dragging both forehand and serve."

## 8. Briefing — high-order, framework-first

`briefing.assemble_context` re-tiers the ~2k-token packet from a flat top-8 pattern list to a
framework-organized structure ("assembled, not dumped", deeper):

1. **Headline** — heaviest framework(s) + `valence_state` ("trunk_stability is your cross-cutting
   limiter; core+shoulder active 20+ sessions, shifting toward maintenance but not yet automatic").
2. **Cross-stroke transfer gap** — same framework element, different stroke states ("takeback solid
   on forehand, still fluctuating on backhand — the transfer isn't complete").
3. **Regression alerts** — any `relapsed` concept ("shoulder stability you found by session 46
   regressed at 47 — watch it").
4. **Wins** — `resolved`/`consolidated` concepts.
5. **Support** — stroke scores + deltas + top similar episodes.

The session-1-vs-late-session arc upgrades from "generic vs specific" to "generic vs a coach that
understands your body structure, attributes across strokes, and flags what regressed."

## 9. Frontend

- **Stroke radar stays the hero** (Dashboard) — unchanged.
- **New "Framework Progress" strip** — 5 frameworks, each showing a categorical band
  (weakness / improving / consolidated / regressed) + a trend arrow, expandable to its concepts.
  Categorical + trend, no fake-precise number. This is where the self-evolving memory becomes
  visible to judges.
- **Scout Report becomes a hierarchical tree** — `framework ▸ concept (seen N× across strokes,
  valence) ▸ child patterns` — instead of a flat card list. `relapsed` and `resolving` get distinct
  badges alongside the existing new/reinforced/fading/resolved tags.

## 10. Data model — schema deltas (append-only additions)

```sql
-- observations: valence at extraction (§3)
ALTER TABLE observations ADD COLUMN evidence_type TEXT DEFAULT 'neutral';
ALTER TABLE observations ADD COLUMN recurrence_marker INTEGER DEFAULT 0;
ALTER TABLE observations ADD COLUMN intensity TEXT DEFAULT 'low';

-- patterns: state machine + framework membership (§5, §6)
ALTER TABLE patterns ADD COLUMN concept_id INTEGER REFERENCES concepts(id);
ALTER TABLE patterns ADD COLUMN improvement_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE patterns ADD COLUMN relapse_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE patterns ADD COLUMN runs_since_last_issue INTEGER NOT NULL DEFAULT 0;
-- status enum widened to include 'resolving'; last_change enum widened
-- (relapsed/improving/reactivated) — both are TEXT, no DDL change.

-- concepts: emergent middle tier (§6)
CREATE TABLE IF NOT EXISTS concepts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    label         TEXT NOT NULL,                 -- slug, e.g. 'core_engagement'
    framework     TEXT NOT NULL,                 -- one of the 5 fixed frameworks
    strength      REAL NOT NULL DEFAULT 0.5,     -- noisy-OR of member patterns (derived)
    valence_state TEXT NOT NULL DEFAULT 'weakness',
    status        TEXT NOT NULL DEFAULT 'active',
    last_change   TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- concept_runs: slow-loop ledger (§6.1)
CREATE TABLE IF NOT EXISTS concept_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at       TEXT NOT NULL DEFAULT (datetime('now')),
    patterns_scanned INTEGER NOT NULL DEFAULT 0,
    ops_json         TEXT NOT NULL DEFAULT '{}',
    status           TEXT NOT NULL DEFAULT 'ok',
    error            TEXT
);

-- framework health trend (§7)
CREATE TABLE IF NOT EXISTS framework_score_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_run_id INTEGER REFERENCES concept_runs(id),
    framework     TEXT NOT NULL,
    health        REAL NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- meta: the slow-loop cursor, mirroring consolidation_cursor
INSERT OR IGNORE INTO meta (key, value) VALUES ('concept_cursor', '0');
```

Live framework health is computed on read from `concepts` (like overall/focus today); only the
trend is persisted. All changes are additive — existing rows keep working (Problem: none migrate).

## 11. Config — extend the one tunable block in `config.py`

```python
# --- State machine gates (§5.4) ---
RESOLVE_IMPROVEMENTS_K = 2   # improvements to confirm resolved
RESOLVE_SILENT_RUNS_S  = 2   # runs with no issue to confirm resolved
REMINDER_ONLY_DECAY_M  = 3   # reminder-only runs before gentle decay begins
# --- Slow loop (§6) ---
CONCEPT_CADENCE_N        = 5   # run slow loop every N sessions ...
CONCEPT_UNCLUSTERED_MIN  = 3   # ... OR when this many active patterns are unclustered
CONCEPT_NEW_MIN_MEMBERS  = 2   # min cluster size to spawn a new concept
# --- Framework health (§7) ---
FRAMEWORK_HEALTH_BASELINE = 60
```

## 12. Validation — replay the real corpus (the "experimental dry-run")

Before finalizing constants, replay all 67 `data/seed_sessions.jsonl` sessions through the full
pipeline and assert the state machine matches ground truth read from the notes. Two hand-traced
arcs are encoded as regression tests:

- **`core_engagement` → maintenance-fade.** Born ~lesson 15 (reminder), spikes to `issue`+high at
  lesson 16 ("最大的坏毛病"), then a long reminder-only streak → after M runs drifts to `fading`,
  still mentioned but becoming automatic through lessons 88–94. Never hard-resolves, never
  hard-relapses.
- **`shoulder_stability` → relapse at lesson 47.** Improvement at 46 ("找到平衡感") → `resolving`;
  lesson 47 "又不稳啦…又回去啦" = issue + recurrence_marker → `active` + `last_change=relapsed`,
  `relapse_count=1`.

Tune `K/S/M` and the framework-health coefficients so these (and other real resolve/relapse events)
land where the notes actually show them. Unit tests (real SQLite, LLM faked at `qwen.chat`) cover:
each transition-table cell; the reminder rule (short hold vs long fade); relapse vs reactivate;
noisy-OR aggregation; assign-stickiness + new_concept threshold; concept_runs replay reproducing
the graph; framework_health monotonicity as concepts resolve.

## 13. Migration & re-derivability

All schema changes are additive. Existing patterns get `concept_id=NULL` and are picked up by the
first slow-loop run. The append-only truth (`sessions` + `observations`) is untouched, so the
entire semantic + concept + framework layers can be wiped and re-derived at any time (e.g. after a
prompt improvement) with zero data loss — the core invariant the redesign preserves and extends.

## 14. Deferred / future work (carry into the execution plan as TODOs)

- **`merge` / `split` concept ops** — designed in §6.2 (merge into the incumbent id; split retains
  the trunk id; merged-away concepts kept with a `merged_into` pointer, never deleted). Deferred
  from v1: they are the highest-risk structural operations; v1 ships assign + new_concept, which is
  already a complete self-evolving loop.
- **Positive polarity patterns** — explicitly modeling acquired *strengths* (not just
  resolved weaknesses). v1 represents strengths as resolved weaknesses.
- **Intensity-weighted boost** — let `intensity=high` move strength more than `low`.
- **Multi-user framework validation** — confirm the 5 fixed frameworks generalize beyond this
  player/coach; the emergent concept layer is expected to absorb vocabulary differences.

## 15. Module responsibilities (which files change)

| Module | Change |
|---|---|
| `models.py` | `Observation` gains `evidence_type`, `recurrence_marker`, `intensity` (+ coercion) |
| `prompts/extraction_*.jinja`, `video_extraction_*.jinja` | emit the three valence fields |
| `ingest.py` | pass the new fields through `parse_observations` (unchanged seam) |
| `schema.sql` | §10 additive DDL |
| `config.py` | §11 constants |
| `memory.py` | state-machine `apply_ops` (statuses/counters/relapse); noisy-OR; framework health; root-cause focus; concept CRUD |
| `consolidate.py` | fast loop feeds evidence types into ops; unchanged cursor discipline |
| `concepts.py` *(new)* | slow loop: candidate clustering (embeddings) + `propose_concept_ops` + `apply_concept_ops` + `run_concept_consolidation`; `concept_runs` ledger |
| `prompts/concept_*.jinja` *(new)* | role-based clustering prompt (assign / new_concept, strict JSON) |
| `briefing.py` | framework-first packet re-tiering (§8) |
| `main.py` | `POST /api/concepts/consolidate`, `GET /api/frameworks`; `/api/patterns` gains concept grouping |
| frontend | Framework Progress strip; hierarchical Scout Report; relapsed/resolving badges |

## 16. Rubric mapping (MemoryAgent track — deepen the existing story)

| Official focus area | Rally mechanism (after this redesign) |
|---|---|
| Efficient memory storage & retrieval | Two-timescale consolidation: fast per-session ops + slow concept clustering that compresses fragmenting patterns into a bounded framework tree |
| Timely forgetting of outdated information | Valence-driven lifecycle: reminder-only → automatic → fade; strength decay + fade floor; relapse re-opens only on real regression |
| Recalling critical memories in limited context | Framework-first briefing packet: ranked frameworks + cross-stroke transfer + regression alerts, ~2k tokens regardless of history length |
