# Session Deletion — Revised Design

**Date:** 2026-07-13
**Status:** approved

## Problem

The current `delete_session` (in `agent.py:104-179`) does a full wipe-and-rebuild:
deletes all derived state (patterns, concepts, scores, consolidation_runs,
concept_runs, framework_score_history, briefings) and re-consolidates from
scratch via LLM calls. This loses pattern/concept state transitions (e.g.,
active → resolving → resolved) and produces non-deterministic results.

## Goal

Delete a session's episodic records only, recalculate dimension scores by
reversing EWMA, and leave pattern/concept state transitions untouched.

## Design

### 1. Delete episodic data (Tier 1 truth)

Remove the session and all its direct children:

- `DELETE FROM observations WHERE session_id = ?`
- `DELETE FROM score_history WHERE session_id = ?`
- `DELETE FROM embeddings WHERE kind = 'session' AND ref_id = ?`
- `DELETE FROM sessions WHERE id = ?`

### 2. Clean up evidence_json in patterns

Remove the deleted session_id from `patterns.evidence_json` so the "seen N×"
count stays accurate:

```
for each pattern:
    evidence = json.loads(evidence_json)
    evidence = [sid for sid in evidence if sid != deleted_session_id]
    UPDATE patterns SET evidence_json = ? WHERE id = ?
```

### 3. Recalculate dimension scores by reversing EWMA

The EWMA formula (from `config.py`): `score_new = α × rating + (1 − α) × score_prev`
with α = 0.35.

Ratings are not stored directly — they come from LLM output during consolidation
and are applied ephemerally. But we can derive the implicit rating from
consecutive score_history entries:

```
rating_i = (score_i − (1 − α) × score_{i−1}) / α
```

Algorithm for each dimension:

1. Load all score_history rows for this dimension, ordered by session_id.
2. Walk through them, deriving each session's implicit rating.
3. Delete the score_history rows for the deleted session.
4. Recompute scores for remaining sessions in order, applying the derived
   ratings via EWMA from the baseline (50), skipping the deleted session.
5. Update each remaining score_history row with the recomputed score.
6. Update `dimension_scores` to the last computed score for this dimension.

This is deterministic — no LLM calls needed.

### 4. Keep untouched (state transitions preserved)

| Table | Reason |
|---|---|
| `patterns` | status, last_change, severity, counters — all preserved |
| `concepts` | label, framework, severity — preserved |
| `consolidation_runs` | historical provenance |
| `concept_runs` | historical provenance |
| `framework_score_history` | health snapshots |
| `briefings` | generated content |
| `embeddings` (kind='pattern') | pattern vectors |

### 5. Consolidation cursor

The `consolidation_cursor` in `meta` stays as-is. The cursor-based
consolidation logic handles gaps naturally — the next run consumes sessions
with id > cursor regardless of whether the deleted session's id sits in
between.

## Edge cases

- **Deleting the only session:** scores revert to baseline 50 for all
  dimensions, patterns/concepts remain (they may show stale data, but the
  user explicitly chose to keep state transitions).
- **Deleting a session with no score_history:** no score recalculation needed;
  just clean up the episodic data and evidence_json.
- **Deleting a session that has not been consolidated:** the session's id is
  ≤ cursor, so it won't be in score_history; just delete its rows.
- **404 for non-existent session:** kept as-is.

## Files changed

- `backend/app/agent.py` — rewrite `delete_session` method
- `backend/tests/test_sessions_api.py` — update `test_delete_session_preserves_remaining_patterns`