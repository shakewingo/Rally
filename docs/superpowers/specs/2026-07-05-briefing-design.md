# Rally — Day 3: Retrieval + Briefing (design)

**Date:** 2026-07-05 · **Day:** 3 (retrieval + briefing) · **Status:** approved, ready for plan

## 1. Goal

Turn the accumulated memory (Day-2 patterns + scores) into a short, personalized **pre-session
briefing** — the product's money-shot: **generic at session 1, specific and personal at session
8**, from the *same* code. Success = a briefing generated from the memory state reads generic
when memory is thin and specific when memory is rich, with the difference attributable entirely
to accumulated memory.

**Explicitly excluded** (decided in brainstorming):
- **No embeddings / cosine.** The evidence graph (`patterns.evidence_json`) + structured
  extraction already encode relevance; a fuzzy read layer would be redundant (the same YAGNI we
  rejected for text retrieval). The `embeddings` table stays unused.
- **No raw-log echoing.** The briefing must never dump session notes or re-list observations —
  that content lives in the Journal. It *synthesizes*.
- **No pattern re-listing.** Enumerating patterns is the Scouting Report's job (Day 4). The
  briefing *prioritizes and advises*.

## 2. Technique: assemble (code) → reason (one LLM call)

The advice is LLM-generated but reasons over the **consolidated memory**, never raw logs. This is
the direct answer to the MemoryAgent track's "recall critical memories within limited context
windows" — by *assembly*, not retrieval-dump: the packet is ~constant size regardless of history
length, because consolidation already did the aggregation at write time.

```
Stage A — ASSEMBLE (pure SQL, no LLM):  the ~1–2k-token "memory packet"
  • top ~8 active patterns by strength           (memory.list_patterns)
  • six dimension scores + deltas vs. previous    (memory.get_scores + recent_score_deltas)
  • current focus                                 (memory.current_focus)
  • recently resolved patterns (the "wins")       (patterns WHERE status='resolved')

Stage B — REASON (one qwen3.7-plus call):
  system: coaching prompt — "write a 4–6 sentence pre-session briefing: one focus, one concrete
          adjustment, a strength to lean on, a win to celebrate. Give advice; do not list data."
  user:   <the assembled packet, rendered as compact text>
  → the briefing text

Stage C — STORE: briefings(content, context_json=<the packet: pattern ids, scores, deltas, focus>)
```

Thin memory (session 1) → generic/hedged brief; rich memory (session 8) → specific brief. Same
prompt, different memory.

## 3. Endpoints (on-demand; cost-controlled)

- `POST /api/briefing` → `briefing.generate_briefing(conn)`: assemble → Qwen → store → return
  `{briefing_id, content, grounded_in}`.
- `GET /api/briefing` → the latest stored briefing (`{briefing_id, content, grounded_in, created_at}`)
  or `null` if none.

The frontend calls `POST` after a session's `consolidate` (so the card visibly sharpens as memory
grows) and `GET` on load. The seed does **not** auto-generate briefings by default (token cost);
an optional `--briefing` flag can pre-bake the arc.

## 4. The "grounded in" line

The Stage-A packet is returned as structured `grounded_in` and rendered as a compact chip row
under the advice — e.g. `backhand slice ×5 · backhand 38↓ · serve 71`. Shape:

```json
{
  "focus": "backhand",
  "patterns": [{"statement": "...", "dimension": "backhand", "seen": 5, "strength": 0.82}],
  "scores":   [{"dimension": "backhand", "score": 38.0, "delta": -4.0}, ...]
}
```

Persisted verbatim as `briefings.context_json` — every briefing is traceable to the memory that
produced it.

## 5. Module structure

| File | Change |
|---|---|
| `app/briefing.py` (new) | `BRIEFING_SYSTEM` prompt · `assemble_context(conn) -> dict` · `_render_packet(ctx) -> str` · `generate_briefing(conn) -> dict` (assemble → `qwen.chat` → store → return). |
| `app/memory.py` | + `recent_score_deltas(conn) -> dict[str, float]` (per-dimension latest-minus-previous from `score_history`); + `resolved_patterns(conn)` (or reuse `list_patterns` filtered) for the wins. |
| `app/main.py` | + `POST /api/briefing`, `GET /api/briefing`. |
| `app/config.py` | + `BRIEFING_TOP_PATTERNS = 8` (tunable). Model = `QWEN_CHAT_MODEL` (same as consolidation). |
| `frontend/src/App.tsx` | "Before your next session" card: advice + grounded-in chips + subtle refresh; `GET` on load, `POST` after consolidate. |

`briefings` table already exists (`id, created_at, content, context_json`) — **no schema change**.

## 6. Data details

- **Score deltas:** for each dimension, `delta = latest score − previous score` from
  `score_history` (two most recent rows for that dimension; `0.0` if fewer than two). Drives the
  ↑/↓ chips and gives the LLM trend signal.
- **Latest briefing:** `GET` returns the highest-`id` row from `briefings`, `content` + parsed
  `context_json` as `grounded_in`.
- **Thin-memory case:** no short-circuit — even all-50 scores and one 0.5 pattern produce a valid
  (generic) briefing. That *is* the session-1 case and is desirable.

## 7. Testing (TDD; mock only at the `qwen.chat` seam)

**`tests/test_briefing.py`**
- `memory.recent_score_deltas` (real SQLite): two score_history rows → correct signed delta; one
  row → 0.0; none → absent/0.0.
- `briefing.assemble_context` (real SQLite, no mock): seed patterns + scores + a resolved pattern
  → packet has top-K patterns (strength desc, capped, active only), six scores with deltas,
  correct focus, and the resolved win; excludes faded; excludes raw notes.
- `briefing.generate_briefing` (mock `qwen.chat` → canned advice): stores a `briefings` row with
  `content` + `context_json`; returns `{briefing_id, content, grounded_in}`; `grounded_in` matches
  the packet.

**`tests/test_briefing_api.py`** (fake `qwen.chat`)
- `POST /api/briefing` → 200/201 with `content` + `grounded_in`; a row persists.
- `GET /api/briefing` → the latest; `null` when none exist.
- End-to-end on thin memory (fresh DB, all scores 50, no patterns) → still returns a briefing.
- one `@pytest.mark.live` (real Qwen): after seeding + consolidating a couple of sessions, a
  briefing mentions the reinforced dimension.

Run: `cd backend && uv run pytest` (fast, LLM faked) · `uv run pytest -m live -o addopts=""` (+ live).

## 8. Demo mechanics

"Session 1 vs session 8" = call `POST /api/briefing` at two depths along the D2 curated seed
replay (`--lessons … --consolidate`). Same code and prompt; the contrast is purely accumulated
memory. The briefing card is the centerpiece of the <3-min demo.

## 9. Risks / notes

- **Briefing is pure generation** (unlike consolidation, no code-applied math) — so quality rides
  on the prompt + the assembled packet. Mitigation: keep the packet tight and structured; the
  `grounded_in` line + `context_json` make every claim traceable to memory.
- **Token cost:** one `qwen3.7-plus` call per briefing; on-demand + no seed auto-gen keeps it
  bounded. `enable_thinking=False` as everywhere.
- **Not redundant with the Scouting Report:** Scouting Report = state (list of patterns);
  Briefing = one prioritized, forward-looking action plan. The prompt forbids enumeration.
