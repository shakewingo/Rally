# Bilingual AI content (EN / 中) — design

**Date:** 2026-07-09 · **Branch:** `feature/bilingual-ai-content` · **Status:** approved for planning

## 1. Goal

Let a user read Rally's **AI-generated prose** in either English or Chinese, chosen by a
manual header toggle. Rally generates content in English today (even from Chinese notes); this
feature makes that content viewable in Chinese on demand, translated at view-time and cached.

Non-goal: translating the UI chrome (labels, buttons, headings) — those stay English. Non-goal:
changing how content is generated — generation stays English and remains the canonical, traceable
source of truth.

## 2. Scope — the translatable surface

Only Rally's own generated prose is translated:

| Surface | Field | Translate? |
|---|---|---|
| Briefing card | `briefing.content` | ✅ |
| Scout Report | `pattern.statement` | ✅ |
| Journal (video sessions only) | observation `situation` / `outcome` / `error_pattern` | ✅ |
| Journal | `raw_note`, `source_ref` | ❌ user's verbatim words (often already Chinese) |
| Everywhere | dimension / framework / concept / tag labels (`dimLabel`, `frameworkLabel`, `conceptLabel`, `TAG_STYLE`) | ❌ fixed enums = UI chrome, stays English |

Observation fields are only rendered in the Journal for `source === 'video'` sessions (text-session
observations are not shown); the translate call site follows that same condition.

**Accepted consequence:** a translated Scout Report card reads as a Chinese statement with English
enum labels ("反手切削飘长 · Backhand · strengthened"). This is the intended result of
"AI-content-only / UI-stays-English." If undesired later, the enum labels are a static ZH map with
no API call — explicitly out of scope here.

## 3. Chosen approach — generic batched translate endpoint + cache

One translation path for every AI string. No changes to `patterns` / `briefings` / `observations`.
The cache is a pure derived view (wipeable anytime), consistent with the project's append-only-truth
/ recomputable-views philosophy.

Rejected alternative — per-entity `_zh` columns filled lazily: more schema churn, per-type plumbing
repeated, does not generalize. Approach A is uniform and touches no domain tables.

## 4. Backend

- **New table** (`schema.sql`):
  ```sql
  CREATE TABLE IF NOT EXISTS translations (
      source_hash     TEXT NOT NULL,   -- hash of source_text
      target_lang     TEXT NOT NULL,   -- 'zh' (‘en’ never stored — identity)
      source_text     TEXT NOT NULL,
      translated_text TEXT NOT NULL,
      created_at      TEXT NOT NULL DEFAULT (datetime('now')),
      PRIMARY KEY (source_hash, target_lang)
  );
  ```
- **New module** `backend/app/translate.py` — `translate_batch(conn, texts, target) -> list[str]`:
  1. `target == "en"` → return `texts` unchanged (all source is English today; no call).
  2. Dedupe input; look up each unique text in `translations` by `(source_hash, target)`.
  3. Send only cache-misses in **one** `qwen.chat` call — JSON array in → index-aligned JSON array
     out, reusing the existing fence-strip / strict-JSON parse discipline used elsewhere in the code.
  4. Write new translations to the cache; return results aligned to the original `texts` order
     (including duplicates).
  5. On parse/LLM failure: return originals (never blank the UI); do not write cache.
- **New prompt** `backend/prompts/translate_system.jinja`: translate tennis-coaching text to
  `{{ target }}`; keep tennis terms natural; preserve meaning; add no commentary; return a JSON array
  the same length/order as the input. Model = default `QWEN_CHAT_MODEL` (`qwen3.7-plus`),
  `thinking=False` (translation is cheap).
- **New route** `POST /api/translate` in `main.py`, wired through the existing `db.get_db`
  dependency:
  - Request: `{ "texts": string[], "target": "zh" | "en" }`
  - Response: `{ "translations": string[] }` (same length/order as `texts`).

## 5. Frontend

- **`LangContext`** — `{ lang: 'en' | 'zh', setLang }`, initialized from `localStorage`
  (fallback `'en'`), persisted on change. Provider wraps `<App>`.
- **Header toggle** — a small `EN / 中` chip in the existing header (next to "memory-first coach").
- **`useTranslated(texts: string[]): string[]`** hook:
  - `lang === 'en'` → returns `texts` unchanged.
  - `lang === 'zh'` → returns cached ZH where available, else the original as fallback while a
    batched `POST /api/translate` request resolves; results memoized in a module-level `Map` keyed by
    `` `${hash}|${target}` `` so overlapping strings dedupe and re-flips are instant.
  - Never blanks the UI: originals show until (and unless) a translation arrives.
- **Three call sites:** `BriefingCard` (`[content]`), `ScoutReport` (all pattern statements in one
  batch), `Journal` (video observation fields). Small volumes → a handful of requests total, deduped
  by the shared cache.

## 6. What does NOT change

- Content generation stays English (canonical + traceable).
- No memory / consolidation / scoring / briefing-generation logic touched.
- `raw_note`, `source_ref`, and all enum labels untouched.

## 7. Testing

- `translate_batch`: cache-miss (calls Qwen, writes cache), cache-hit (no call), batching +
  index alignment with duplicates, `en` passthrough, LLM-failure fallback to originals. Real SQLite,
  `qwen.chat` faked — matching the repo's existing TDD style.
- `POST /api/translate`: happy path, `en` passthrough, empty `texts`.
- One opt-in `-m live` end-to-end translation test.
- Frontend build clean; toggle flips content and persists across reload.
