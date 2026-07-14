# Beta Launch — Font Scaling, Access Control, Product Tour & Monitoring

**Date:** 2026-07-14
**Status:** approved

## Overview

Three independent optimizations to prepare Rally for its first public beta release:

1. **Font scaling** — one-line global 115% increase for visual comfort.
2. **Beta access control & monitoring** — invite-code gating, daily token budget, floating feedback link.
3. **Product tour** — 6-step guided overlay explaining the 3-tier memory system and each UI section.
4. **Video journal content styling** — structured, color-coded observation cards for video log entries.

---

## 1. Font Scaling

### Problem

Current typography scale reads too small; users want an overall ~115% increase.

### Design

**One-line change** in `frontend/src/index.css`:

```css
html, body, #root { min-height: 100%; }
body {
  font-size: 115%;   /* ← NEW: cascade-zoom the entire typography scale */
  background: ...
}
```

Because Tailwind v4 and the custom typography classes use `rem` units (or the `text-[Npx]` syntax which Tailwind transpiles to `rem`), scaling `font-size` on `body` proportionally enlarges everything. The 5 explicit CSS classes resolve to:

| Class | Before | After (approx) |
|-------|--------|----------------|
| `.display` | 24px | 27.6px |
| `.heading` | 16px | 18.4px |
| `.body` | 14px | 16.1px |
| `.caption` | 12px | 13.8px |
| `.micro` | 10px | 11.5px |

**Trade-off:** px-based values (inline styles, SVG dimensions, fixed layout sizes) are NOT scaled. These are mostly decorative (card borders, border-radius, accent bars) and do not affect readability.

### Files touched

- `frontend/src/index.css` — add `font-size: 115%` to `body` rule.

---

## 2. Beta Access Control & Monitoring

### 2.1 Invite Codes

**Pre-generated invite codes** stored in a simple SQLite table or JSON file. No admin UI — you generate codes manually and add them to the DB.

**Schema** (`invite_codes` table):

| Column | Type | Description |
|--------|------|-------------|
| `code` | TEXT PK | The invite code string (e.g., `RALLY-BETA-001`) |
| `max_uses` | INTEGER | How many times this code can be used |
| `used` | INTEGER DEFAULT 0 | Current usage count |
| `created_at` | TEXT | Timestamp |

**Flow:**

- Frontend: on first visit, user sees a code-entry screen (simple input + submit).
- Backend: `POST /api/invite/validate` → checks `code` exists and `used < max_uses`. On success, sets a signed cookie/token so subsequent requests pass.
- Middleware: a FastAPI dependency checks the token on every protected endpoint. Missing/invalid → 403.

**Code generation** (manual, one-time):

```bash
python -c "import secrets; print('RALLY-BETA-' + secrets.token_hex(4).upper())"
```

Generate 50–100 codes, insert into the DB manually.

### 2.2 Daily Token Budget

Simple in-memory counter + optional SQLite persistence for crash recovery.

**Config** (`config.py`):

```python
DAILY_TOKEN_BUDGET = int(os.getenv("DAILY_TOKEN_BUDGET", "1_000_000"))
TOKEN_BUDGET_WARN_RATIO = float(os.getenv("TOKEN_BUDGET_WARN_RATIO", "0.8"))
```

**Counter** (in-memory, with SQLite fallback):

```python
class TokenBudget:
    def consume(self, tokens: int) -> bool:
        """Return True if within budget, False if exceeded."""
        today = date.today().isoformat()
        if self._date != today:
            self._date = today
            self._used = 0
        if self._used + tokens > config.DAILY_TOKEN_BUDGET:
            return False
        self._used += tokens
        return True
```

**Enforcement:**

- Every LLM call in `qwen.py` reports token usage to `TokenBudget.consume()`.
- If budget exceeded, raise `HTTPException(status_code=429, detail="Daily token budget reached. Please try again tomorrow.")`.
- When usage exceeds `TOKEN_BUDGET_WARN_RATIO * DAILY_TOKEN_BUDGET`, log a warning.

**Admin endpoint** (optional, for quick check):

```
GET /api/admin/usage → {"used": 720000, "budget": 1000000, "date": "2026-07-14"}
```

### 2.3 Feedback Entry

Floating button in bottom-right corner, always visible.

**Frontend:**

```tsx
// FloatingFeedback.tsx — a fixed-position element
<a href="https://tally.so/r/..." target="_blank" rel="noopener"
   className="fixed bottom-6 right-6 z-50 chip rounded-full px-4 py-2 ...">
  💬 Feedback
</a>
```

- Links to a Tally.so / Google Forms / 问卷星 URL configured via env var `FEEDBACK_URL`.
- Opens in new tab — no frontend modal, no backend API.

### Files touched

- `backend/app/config.py` — add `DAILY_TOKEN_BUDGET`, `TOKEN_BUDGET_WARN_RATIO`, `FEEDBACK_URL`, `INVITE_CODE_SECRET`.
- `backend/app/main.py` — add invite validation endpoint, budget middleware, admin usage endpoint.
- `backend/app/qwen.py` — integrate `TokenBudget.consume()` after each LLM call.
- `frontend/src/App.tsx` — add invite gate screen, floating feedback button.
- `frontend/src/index.css` — feedback button styles.

---

## 3. Product Tour

### 3.1 Trigger

Floating `?` button in bottom-right corner (positioned above the feedback button). Clicking it starts the tour. The button is always visible but can be dismissed after first view.

```tsx
// FloatingTourButton.tsx
<button className="fixed bottom-20 right-6 z-50 w-10 h-10 rounded-full bg-[var(--blue)] text-white ...">
  ?
</button>
```

### 3.2 Tour Component

A `TourOverlay` component that:
- Renders a semi-transparent backdrop over the full page.
- Highlights the target element with a glowing border / cutout effect.
- Shows a tooltip card with step content, a progress indicator (e.g., "2 / 6"), and "← Back / Next →" navigation.
- Allows closing at any time via an "✕" button or clicking the backdrop.
- Persists "tour completed" in `localStorage` so it doesn't auto-show on return visits.

### 3.3 Tour Steps

Each step targets a specific DOM element via `data-tour` attributes.

#### Step 1: 3-Tier Memory System Overview

- **Target:** full page (centered overlay, no highlight).
- **Content:** A neural-network-style node diagram showing:

```
  [Observation] [Observation] [Observation] [Observation]
       \            |            |           /
        \           |            |          /
        [Pattern]  [Pattern]   [Pattern]   [Pattern]
              \       |           |       /
               \      |           |      /
               [Concept]     [Concept]
                     \           /
                      \         /
                      [Briefing]
```

- **Explanation:** "Rally 从你的日志中提取观察 (Observations)，发现重复模式 (Patterns)，归为概念 (Concepts)，最终生成一份简报 (Briefing)。每一层向上抽象，从具体到概括。"

#### Step 2: Log a Session

- **Target:** the text input area at the top of the page.
- **Content:** "在这里记录你的任何想法、经历、反思。Rally 会从你的文字中提取关键信息，更新你的记忆系统。"

#### Step 3: Journal

- **Target:** the Journal card/section.
- **Content:** "每当你记录一条 Session，Rally 的 3-tier 记忆系统就会启动。它会提取 Observation（观察点），这些是你日志中具体的事实、想法、和行动。点击任意 session 可以查看它的 observations。"

#### Step 4: Scouting Report

- **Target:** the Scout Report card.
- **Content:** "Scouting Report 展示 Rally 从你的日志中发现的 Patterns（模式）。"
  - **Pattern 生成：** 当多个 observation 指向同一主题时，Rally 会生成一个 pattern。
  - **状态 (Status)：** active（活跃中）、resolving（消退中）、resolved（已解决）。新发现为 active，不再出现时逐渐消退。
  - **Score：** 综合了出现频率、最近性、和重要性。越高表示这个 pattern 越显著。
  - **Seen X times：** 这个 pattern 在日志中出现了多少次。
  - **Concept：** 每个 pattern 属于一个 concept 框架，帮助组织你的记忆维度。

#### Step 5: Dashboard — Stroke Score & Framework Health

- **Target:** the Dashboard card.
- **Content (left side — Stroke Score):** "六个维度的分数，每个维度通过 EWMA（指数加权移动平均）计算，越近的日志权重越高。这反映了你当前各维度记忆的活跃程度。"
- **Content (right side — Framework Health):** "Framework Health 展示每个 concept 框架的健康状态。State 表示框架当前状态，Score 由框架下的 patterns 综合计算得出。展开可以看到具体包含哪些 concept。"

#### Step 6: Briefing

- **Target:** the Briefing card.
- **Content:** "Briefing 是 Rally 记忆系统的最终输出。它综合了当前最活跃的 patterns、维度分数、和关注点，用自然语言总结你的记忆状态。你可以随时刷新生成新的 briefing。"

### 3.4 Implementation Strategy

The tour is implemented as a lightweight React component with no external library dependency:

```tsx
// TourOverlay.tsx
interface TourStep {
  target: string;        // CSS selector for the highlighted element
  title: string;         // Step title
  content: string;       // Explanation text (supports JSX for diagrams)
  placement: 'top' | 'bottom' | 'left' | 'right' | 'center';
}
```

- `data-tour` attributes added to key elements in App.tsx (e.g., `data-tour="journal"`, `data-tour="scout-report"`).
- Tooltip positioning uses `getBoundingClientRect()` for the target element.
- The neural-network diagram in Step 1 is rendered as inline SVG or CSS-only.

### Files touched

- `frontend/src/components/TourOverlay.tsx` — new component.
- `frontend/src/components/FloatingTourButton.tsx` — new component.
- `frontend/src/components/FloatingFeedback.tsx` — new component.
- `frontend/src/App.tsx` — add `data-tour` attributes, integrate tour components.
- `frontend/src/index.css` — tour overlay styles (backdrop, highlight, tooltip card).

---

## 4. Video Journal Content Styling

### 4.1 Problem

Video log journal content currently renders observations as plain text clauses joined with `; ` — no visual distinction between situation, outcome, and error pattern. When error pattern is absent, the field is simply omitted, leaving users unsure whether the analysis found nothing or something went wrong.

**Current rendering** (one line per observation):
```
[00:03-00:09] 正手 — situation: under pressure; outcome: ball went long; error: late contact
```

### 4.2 Design

Each observation is rendered as a structured block with three labeled sections, each using a distinct accent color from the existing design system:

| Field | Label (zh/en) | Accent | Purpose |
|-------|--------------|--------|---------|
| `situation` | 情境 / Situation | Blue (`var(--blue)`) | Contextual info, neutral |
| `outcome` | 结果 / Outcome | Amber (`var(--amber)`) | What happened, notable |
| `error_pattern` (non-null) | 错误 / Error | Clay (`var(--clay)`) | Technical flaw, actionable |
| `error_pattern` (null/empty) | 未发现 error pattern | Green (`var(--green)`) | Explicit "nothing found" placeholder |

**Layout:**
```
┌────────────────────────────────────────────────┐
│ ▸ 00:03-00:09  正手                             │
│   ┃ 情境  under pressure, second serve return  │ ← blue left border
│   ┃ 结果  ball went long past baseline         │ ← amber left border
│   ⚠ 错误  late contact, racquet face open      │ ← clay left border
│                                                  │
│ ▸ 00:15-00:18  反手                             │
│   ┃ 情境  open stance, deep ball               │
│   ┃ 结果  clean cross-court return             │
│   ✓ 未发现 error pattern                        │ ← green, faint text
└────────────────────────────────────────────────┘
```

**Key behaviors:**
- Each section uses a **2px left border** in its accent color + 4px left padding, creating a clear visual hierarchy within each observation.
- A **small label chip** (情境/结果/错误) prefixes each field value, replacing the current inline `situation:` / `outcome:` / `error:` prefixes.
- **Error pattern placeholder**: when `error_pattern` is null or empty, render a green "未发现 error pattern" (or "no error pattern detected" in English) in faint text — the user knows the analysis ran and found nothing wrong.
- Fields that are null are simply omitted (except error pattern which gets the placeholder).
- Observations are separated by a subtle horizontal rule or spacing.

### 4.3 Implementation

**`ObservationLine` in `frontend/src/components/Journal.tsx`:**
- Replace the current `clauses.join('; ')` single-line approach with individual `<div>` sections.
- Each section gets a colored left border + label chip + value text.
- Add a `SectionRow` helper that takes `accentColor`, `label`, and `value`.

**`frontend/src/index.css`:**
- Add `.obs-section` class — flex row with 2px left border, 4px left padding, 6px top/bottom padding.
- Reuse existing `.chip` class for field labels.

**Translations** (`useTranslate.ts`):
- Add keys: `situation`, `outcome`, `error`, `no error pattern detected`.

### 4.4 Files touched

- `frontend/src/components/Journal.tsx` — rewrite `ObservationLine` component.
- `frontend/src/index.css` — add `.obs-section` style.
- `frontend/src/useTranslate.ts` — add translation keys if missing.

---

## 5. Non-Goals

- No user authentication system (beyond invite codes).
- No per-user token budget tracking (global budget only).
- No admin UI for invite code management (manual DB insert).
- No analytics dashboard (use DashScope console for cost tracking).
- Tour does NOT auto-play — user must click `?` to start.

---

## 6. Rollout Order

1. **Font scaling** (independent, ~1 line change).
2. **Video journal content styling** (frontend-only, independent).
3. **Invite code + token budget** (backend middleware, then frontend gate).
4. **Feedback button** (trivial frontend addition).
5. **Product tour** (largest piece, depends on stable UI layout).