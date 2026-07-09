# Rally — Dual-axis dashboard UI (design)

**Date:** 2026-07-09 · **Status:** approved, ready for plan

## 1. Goal & motivation

The memory core now scores on two axes (stroke dimensions + framework health, see
`2026-07-07-memory-core-redesign-design.md`), but the dashboard still only surfaces the stroke
axis. The right-hand "Dimensions" card is a flat list of the six stroke scores; the framework
axis — the redesign's headline feature — is invisible, and the weakest stroke's `top_patterns`
(already computed by `get_focus`) are never shown.

This is a **frontend-only enhancement plus one small backend cleanup**. Every value it needs
already ships on `/api/scores`, `/api/focus`, and `/api/frameworks`; no new endpoints, no new
derivations. The three dashboard sections are reworked to present both axes:

- **Report card** keeps the stroke hexagon but shows the per-dimension **delta** at each vertex.
- **Dimensions → Framework health** replaces the stroke bar-list with the 5 fixed frameworks,
  each with health + trend + band, expandable to its concepts and their valence states.
- **Current focus** uses the full `get_focus()` payload — framework hero + weakest stroke + the
  stroke's top patterns as the "why".

**Success =** both axes are legible at a glance; no stroke information is lost when the bar-list
is removed (deltas move to the radar); the framework axis and its emergent concepts become visible;
`current_focus()` (dead in production) is removed with its tests retargeted.

## 2. Data & component architecture

No backend additions — only a removal (§6). All UI data already exists:

| Source | Shape (relevant fields) |
|---|---|
| `GET /api/scores` | `{ dimensions: [{dimension, score, delta}], overall, streak }` |
| `GET /api/focus` | `{ stroke: {dimension, score, top_patterns:[{statement}]} \| null, framework: {framework, health, band} \| null }` |
| `GET /api/frameworks` | `[{framework, health, severity, band, trend, breadth, concepts:[{label, valence_state, severity, ...}]}]` |

Frontend changes:

- **`App.tsx`** gains `loadFrameworks()` → `GET /api/frameworks`, wired into both the mount
  `useEffect` and the post-log `Promise.all` (alongside scores/focus/patterns/sessions). A new
  `frameworks` state is passed to `Dashboard`.
- **`types.ts`** gains a `Framework` interface and display helpers:
  - `bandLabel(band)` / `bandColor(band)` for the categorical band + valence chips.
  - `deltaColor(delta)` / `deltaStr(delta)` are lifted out of `Dashboard` into `types.ts` so the
    radar vertex chips and the framework trend arrows share one implementation.
- **`Dashboard`** signature becomes `{ scores, focus, frameworks }`. It keeps today's
  `grid lg:grid-cols-2` layout:
  - **Left card** = Report card (radar + overall ring) — §3.
  - **Right card** = Framework health list + streak in the header + Current focus at the bottom — §4, §5.

Band/valence share one color scale: `consolidated → green`, `improving → blue`,
`weakness → amber`, `regressed → clay` (existing CSS vars `--green/--blue/--amber/--clay`).

## 3. Report card (left) — radar with vertex value chips

The hexagon (`Radar`) is structurally unchanged: same rings, same axes, same current-state polygon
and dots. The only change is the vertex **labels**, which become two lines:

- Line 1: the dimension **score** (e.g. `62`).
- Line 2: the **delta**, colored — `▲+3` green / `▼-2` clay / `·` flat — via the shared
  `deltaColor` / `deltaStr`.

To fit two lines the label radius moves out slightly (`R + 20` → `~R + 26`); implemented as two
`<text>`/`<tspan>` elements per vertex. The dimension name can stay in the label or move adjacent —
implementation detail, but all six names remain visible. The overall ring (`Ring`) is unchanged.

Rationale: this absorbs the per-dimension deltas the old bar-list showed, so removing that list
(§4) loses no stroke information.

## 4. Framework health card (right) — replaces the stroke bar-list

The `DimRow` bar-list and `barColor` helper are removed. The card body becomes the 5 fixed
frameworks (from `/api/frameworks`, always all five, in `FRAMEWORKS` order).

- **Header:** "Framework health" eyebrow on the left; the **streak** block stays top-right,
  unchanged.
- **Each framework row:**
  - framework label + a colored **band chip** (`weakness` / `improving` / `consolidated` /
    `regressed`);
  - a health **bar** (width = `health`%, color by band) + the health **number** + a **trend
    arrow** (`framework.trend` via `deltaColor` / `deltaStr`);
  - a `▾ / ▸` **expand toggle**.
- **Expanded (per-framework, local `useState`):** reveals the framework's **concepts**, each a
  compact line = concept `label` + a **valence chip** (`valence_state`, same color scale) +
  `severity`. **One expand level only** (no drill to patterns — that is the Scout Report's job).
- **Empty framework** (no concepts yet): render the bar at its baseline health, a muted
  "no concepts yet", and **no toggle**.

## 5. Current focus (bottom of right card) — framework hero + stroke + why

Driven entirely by `get_focus()`:

- **Hero line:** framework focus — `frameworkLabel(framework)`, `health N · band`, and a one-line
  rationale ("your biggest cross-cutting limiter right now").
- **Secondary line:** weakest stroke — `dimLabel(stroke.dimension) (stroke.score)`.
- **Why:** `stroke.top_patterns` rendered as 1–2 bullets (their `statement`) — currently fetched
  but unused in the UI.
- **Empty state:** when both `stroke` and `framework` are null, keep today's "No clear focus yet"
  copy. Each axis renders independently, so a present framework with a null stroke (or vice versa)
  shows only the axis that exists.

## 6. Backend cleanup — remove dead `current_focus()`

`Memory.current_focus()` ([memory.py](../../../backend/app/memory.py)) is unused in production
(not in `main.py`, `briefing`, or the frontend). Its logic is identical to
`pick_focus_framework(framework_health())`, which `get_focus` already uses.

- Delete `Memory.current_focus()`.
- Retarget its two tests (`test_frameworks.py` — the `current_focus() == "trunk_stability"` and
  `current_focus() is None` assertions) onto `pick_focus_framework(Memory(conn).framework_health())`
  (checking `["framework"]` / `is None`), preserving the same coverage.
- Update the stale comment referencing `memory.current_focus` in `test_consolidate.py`.

## 7. Out of scope (this round)

- **Scout Report** stays as its current flat active/resolved/faded list. The memory-core
  design-doc §9 hierarchical `framework ▸ concept ▸ pattern` tree is a separate enhancement.
- No new API endpoints, no changes to scoring/health math, no changes to the briefing packet.

## 8. Module responsibilities

| Module | Change |
|---|---|
| `frontend/src/App.tsx` | `loadFrameworks()` + `frameworks` state; wire into mount + post-log refresh; pass to `Dashboard` |
| `frontend/src/types.ts` | `Framework` interface; `bandLabel`/`bandColor`; move `deltaColor`/`deltaStr` here |
| `frontend/src/components/Dashboard.tsx` | radar vertex chips (§3); replace `DimRow` list with framework rows + expand (§4); framework-hero focus block (§5) |
| `backend/app/memory.py` | remove `current_focus()` (§6) |
| `backend/tests/test_frameworks.py`, `test_consolidate.py` | retarget tests + fix comment (§6) |
