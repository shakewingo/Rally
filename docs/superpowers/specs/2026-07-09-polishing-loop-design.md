# Polishing Loop — Memory System Quality Harness & Fix Pass

> Evaluate → analyze → polish → evaluate: a reusable harness for improving Rally's
> three-tier memory design, plus a systematic fix pass over the current pipeline.

## 1. Motivation

The memory system (extraction → pattern matching → concept clustering → briefing) is
working end-to-end, but we haven't systematically evaluated the **quality** of each
intermediate result. Questions we need to answer:

- Are `evidence_type` classifications correct at extraction time?
- Are patterns genuinely mechanism-narrow (one mechanism each), or do they bundle?
- Do near-duplicate patterns proliferate?
- Are concepts grouped by functional role, not surface keyword?
- Is the briefing grounded in the memory packet, or does it invent?
- Does the system generalize beyond one player's Chinese coaching notes?

The polishing loop answers these with a **reusable harness** and a **one-time fix pass**
that produces measurable improvement.

## 2. Deliverables

1. **`backend/scripts/polish.py`** — CLI tool with four subcommands: `inspect`, `judge`,
   `gen`, `diff`, and `report`. Reuses the `MemoryAgent` direct-call API — no new
   backend endpoints needed.
2. **Judge prompts** — stronger-model-as-judge prompts for each tier (extraction,
   pattern matching, concept clustering, briefing). Stored in
   `backend/prompts/judge_*.jinja`.
3. **Mock data** — diverse synthetic sessions covering personas, note styles, languages,
   and cadences for generalization testing.
4. **Fix pass report** — a markdown summary of issues found, fixes attempted,
   before/after scores, and open items.

## 3. Tool design: `polish.py`

### 3.1 `polish.py inspect` — snapshot every tier

Reuses the `MemoryAgent` direct-call pattern from `seed_inspect.py`. Runs selected seed
or mock sessions through the full pipeline and writes a structured snapshot:

```
data/polish/snapshots/<attempt-id>/
  01-observations.json   # all extracted observations with session context
  02-patterns.json       # all patterns with evidence, severity, status
  03-concepts.json       # concept tree with members, framework assignments
  04-scores.json         # dimension scores, deltas, overall, focus
  05-briefing.json       # briefing content + grounding context
  06-pipeline-log.json   # per-session: obs count, diff, timing
```

Args: `--lessons`, `--limit`, `--fresh`, `--mock-dir`, `--attempt-id` (default auto).

### 3.2 `polish.py judge` — stronger model evaluates each tier

Loads a snapshot and calls a configurable judge model (default `qwen-max`) with tier-
specific judge prompts. Each judge receives:

1. The **raw input** the production model saw (session note, observations, patterns, etc.)
2. The **production output** (extracted observations, matched patterns, etc.)
3. The **system prompt** the production model used

Returns structured JSON per tier:

```json
{
  "score": 0-100,
  "issues": [{"severity": "high|medium|low", "description": "...", "location": "..."}],
  "suggestions": ["..."]
}
```

| Tier | Judge evaluates | Key checks |
|---|---|---|
| Extraction | Each observation vs its source note | evidence_type correctness, error_pattern specificity, coverage (missed anything?), precision (invented anything?), recurrence_marker accuracy |
| Pattern matching | Patterns + their observation→pattern matches | Mechanism narrowness (one thing?), near-duplicate detection, match accuracy (observation belongs to this pattern?), unmatched-observation review |
| Concept clustering | Concepts + their member patterns | Functional-role grouping (not keyword), framework assignment correctness, misplaced-pattern detection |
| Briefing | Briefing content vs memory packet | Groundedness (no invented facts), specificity (vs generic), correctness (severity/health direction), actionability |

Thresholds: ≥80 passes, 60-80 needs review, <60 clear problem.

### 3.3 `polish.py gen` — generate diverse mock data

Calls Qwen to generate synthetic sessions in `seed_sessions.jsonl` format with tunable
personas. The generation prompt describes the persona and asks for realistic coaching
notes with realistic progression across sessions. Not template-based — the LLM creates
varied, believable notes that a real player of that type would write.

| Axis | Variants |
|---|---|
| **Skill level** | beginner (fundamental issues), intermediate (mechanism work), advanced (refinements, match play) |
| **Note style** | verbose story-teller, terse bullets, emotional/ranty, technical/drill, English / Chinese |
| **Session type** | lesson (coach feedback), self-practice, match reflection, drill session |
| **Focus area** | serve-heavy, backhand-dominant, all-court, competition/mental |

Output goes to `data/mock/<persona>/sessions.jsonl`. Sessions span 8-12 weeks at
1-3/week cadence so decay/consolidation mechanics get exercised.

Args: `--persona`, `--count`, `--language`, `--cadence` (weekly session count).

### 3.4 `polish.py diff` — compare two snapshots

Loads two attempt directories and prints a structured diff of what changed at each
tier: new/modified/deleted observations, pattern state transitions, concept membership
changes, score deltas, briefing differences.

### 3.5 `polish.py report` — final markdown summary

Reads all snapshots and outputs a markdown report: each fix attempt, what changed,
judge scores before/after, qualitative summary, open issues.

## 4. Fix loop process

```
1. inspect  → snapshot "baseline" from curated seed data
2. judge    → identify issues per tier, ranked by score/severity
3. [fix]    → one isolated change (prompt, model, state machine, config)
4. inspect  → snapshot "<fix-name>"
5. judge    → re-evaluate
6. diff     → confirm improvement
7. repeat 3-6 for each issue category
8. report   → final summary with all before/after evidence
```

**Fix isolation rule:** each attempt changes exactly one thing, so we can attribute
improvement (or regression) to a specific change. Types of fixes:

| Category | What to try |
|---|---|
| Prompt | Reword extraction/pattern/concept/briefing system prompts |
| Model | Upgrade tier from `qwen-plus` to `qwen-max` (or vice versa) |
| State machine | Tune decay, boost, resolve gates, reminder behavior |
| Config | Adjust `NEW_PATTERN_SEVERITY`, `EWMA_ALPHA`, `CONCEPT_CADENCE_N` |
| Briefing context | Change what goes into the memory packet, ordering, limits |

## 5. Measuring improvement

**Quantitative:** judge scores per tier before vs after each fix. Automated metrics:
- Pattern count vs observation count (are patterns too broad or too fragmented?)
- Avg pattern narrowness (word count of `statement` — a proxy for mechanism specificity)
- Near-duplicate rate (same dimension + similar statement)
- Concept member coherence (functional diversity within a concept)
- Briefing length, specificity markers, groundedness checks

**Qualitative:** diff output showing concrete changes — e.g. "lesson 47: 3 observation
evidence_types were wrong; after fix, all correct." "Pattern 'shoulder stability' was a
3-mechanism catch-all; after fix, split into 3 narrow patterns."

**Generalization check:** run the same baseline pipeline over mock data from different
personas; judge scores should not degrade significantly across personas.

## 6. Scope & non-goals

**In scope:**
- Polish harness (`polish.py inspect/judge/gen/diff/report`)
- Judge prompts for all four tiers
- Mock data for ≥3 personas (beginner-CN, intermediate-EN, advanced-EN)
- Systematic fix pass over the real seed data (lessons 15-94, curated arc)
- Before/after report with quantitative and qualitative evidence

**Out of scope:**
- Video ingestion quality (separate polishing loop, per user request)
- Multi-user / trainer view (not a core memory concern)
- Real-time or streaming evaluation
- Automatic prompt optimization (the judge suggests; a human + Claude decides)