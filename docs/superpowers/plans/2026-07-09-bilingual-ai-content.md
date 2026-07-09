# Bilingual AI Content (EN / 中) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let users toggle Rally's entire UI between English and Chinese via a manual header switch. AI-generated prose is translated via Qwen + SQLite cache; fixed labels (dimensions, frameworks, concepts, tags, bands, UI headings) use a static Chinese dictionary. Only "Rally" (brand) and `raw_note` (user's verbatim words) stay in their original language.

**Architecture:** Two-layer translation: (1) a generic batched translate endpoint (`POST /api/translate`) with a `translations` cache table for AI prose; (2) a static `ZH` label map in `types.ts` for all fixed enum/UI strings. Frontend adds a `LangContext` + `useTranslated` hook. No changes to generation, storage, or domain tables.

**Tech Stack:** FastAPI (Python), React 19 + TypeScript, SQLite, Qwen (`qwen3.7-plus`), Jinja2 prompts

## Global Constraints

- Content generation stays English (canonical + traceable); translations are a derived cache
- AI-generated prose (`briefing.content`, `pattern.statement`, observation fields) → Qwen API + SQLite cache
- Fixed labels (dimensions, frameworks, concepts, tags, bands, UI headings/buttons) → static Chinese dictionary map
- `raw_note` and "Rally" brand name are never translated
- Translation failures must never blank the UI — fall back to originals
- `en` target is always a no-op passthrough (no API call)
- Cache is wipeable anytime; it's a pure derived view
- Follow existing code patterns: `monkeypatch.setattr(qwen, "chat", ...)` for mocking, Jinja2 `StrictUndefined` for prompts, `re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)` for fence-stripping
- Commit author uses the user's global git identity (per project CLAUDE.md)

---

## File Structure

| File | Action | Responsibility |
|------|--------|----------------|
| `backend/app/schema.sql` | Modify | Add `translations` table |
| `backend/app/translate.py` | Create | `translate_batch()` core logic + cache |
| `backend/prompts/translate_system.jinja` | Create | Translation system prompt |
| `backend/app/main.py` | Modify | Add `POST /api/translate` route |
| `backend/tests/test_translate.py` | Create | Unit tests for `translate_batch` |
| `backend/tests/test_translate_api.py` | Create | API tests for `POST /api/translate` |
| `frontend/src/types.ts` | Modify | Add Chinese static label maps (`DIM_LABEL_ZH`, `FRAMEWORK_LABEL_ZH`, `TAG_LABEL_ZH`, `BAND_LABEL_ZH`, `UI_ZH`) + update label functions to accept `lang` param |
| `frontend/src/LangContext.tsx` | Create | React context + provider + `useTranslated` hook |
| `frontend/src/App.tsx` | Modify | Wrap in provider, header toggle, static labels, BriefingCard translation |
| `frontend/src/components/Dashboard.tsx` | Modify | All static labels (radar, frameworks, focus, headings) |
| `frontend/src/components/ScoutReport.tsx` | Modify | Batched statement translation + static labels |
| `frontend/src/components/Journal.tsx` | Modify | Batched observation translation + static labels |

---

### Task 1: Add `translations` table to schema

**Files:**
- Modify: `backend/app/schema.sql`

**Interfaces:**
- Produces: `translations` table with columns `source_hash TEXT, target_lang TEXT, source_text TEXT, translated_text TEXT, created_at TEXT`, PK `(source_hash, target_lang)`

- [ ] **Step 1: Add the table to schema.sql**

Append after the `briefings` table (after line 119) and before the bookkeeping section (before line 121):

```sql
-- ============ Translation cache (derived view, wipeable) ============

CREATE TABLE IF NOT EXISTS translations (
    source_hash     TEXT NOT NULL,   -- hash of source_text
    target_lang     TEXT NOT NULL,   -- 'zh' ('en' never stored — identity)
    source_text     TEXT NOT NULL,
    translated_text TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (source_hash, target_lang)
);
```

- [ ] **Step 2: Verify the schema loads**

Run: `cd backend && python -c "from app import db; db.init_db(); print('ok')"`
Expected: `ok` (no errors)

- [ ] **Step 3: Commit**

```bash
git add backend/app/schema.sql
git commit -m "feat: add translations cache table to schema"
```

---

### Task 2: Create translation system prompt

**Files:**
- Create: `backend/prompts/translate_system.jinja`

**Interfaces:**
- Produces: Jinja2 template renderable as `render_prompt('translate_system.jinja', target='Chinese')` — returns a system prompt instructing the model to translate tennis-coaching text to the target language

- [ ] **Step 1: Write the prompt template**

```jinja2
You are a tennis-coaching translator. Translate the given English texts into {{ target }}.

Rules:
- Keep tennis terms natural and idiomatic in {{ target }} (e.g. "topspin" → "上旋", "slice" → "切削").
- Preserve the original meaning exactly. Do not add commentary, explanations, or extra text.
- Return ONLY a JSON array of translated strings, in the same order as the input array.
- If a text is already in {{ target }} or contains untranslatable terms, keep it as-is.
```

- [ ] **Step 2: Verify the template compiles**

Run: `cd backend && python -c "from app.qwen import render_prompt; print(repr(render_prompt('translate_system.jinja', target='Chinese')[:80]))"`
Expected: prints the first 80 chars of the rendered system prompt without errors

- [ ] **Step 3: Commit**

```bash
git add backend/prompts/translate_system.jinja
git commit -m "feat: add translation system prompt template"
```

---

### Task 3: Write `translate_batch` unit tests (TDD)

**Files:**
- Create: `backend/tests/test_translate.py`

**Interfaces:**
- Consumes: `translate_batch(conn, texts, target)` (not yet written)
- Produces: tests that define the contract for the function

- [ ] **Step 1: Write the test file**

```python
"""Unit tests for translate_batch — cache logic and LLM integration.

All Qwen calls are faked at the qwen.chat seam; the DB is real SQLite.
"""

import hashlib
import json

import pytest

from app import qwen


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_translate_batch_en_passthrough(conn):
    """EN target returns texts unchanged with no Qwen call."""
    from app.translate import translate_batch

    texts = ["Backhand slice floats long", "Serve is a weapon"]
    result = translate_batch(conn, texts, "en")
    assert result == texts


def test_translate_batch_cache_hit(conn):
    """When all texts are cached, no Qwen call is made."""
    from app.translate import translate_batch

    texts = ["Forehand cross-court is solid"]
    # Pre-populate the cache directly
    conn.execute(
        "INSERT INTO translations (source_hash, target_lang, source_text, translated_text) VALUES (?, ?, ?, ?)",
        (_hash(texts[0]), "zh", texts[0], "正手斜线很扎实"),
    )
    conn.commit()

    # Patch qwen.chat to fail if called — proves cache hit avoids the call
    def must_not_call(*a, **kw):
        raise AssertionError("qwen.chat should not be called on cache hit")

    import app.translate as tmod
    # We need to monkeypatch at the module level inside translate_batch.
    # translate_batch imports qwen at the top of translate.py, so patch there.
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(tmod.qwen, "chat", must_not_call)
    try:
        result = translate_batch(conn, texts, "zh")
        assert result == ["正手斜线很扎实"]
    finally:
        monkeypatch.undo()


def test_translate_batch_cache_miss_calls_qwen(conn, monkeypatch):
    """Cache miss sends texts to Qwen and writes results to cache."""
    from app.translate import translate_batch

    texts = ["Backhand needs work", "Serve is improving"]
    fake_response = json.dumps(["反手需要加强", "发球在进步"])

    import app.translate as tmod
    monkeypatch.setattr(tmod.qwen, "chat", lambda *a, **kw: fake_response)

    result = translate_batch(conn, texts, "zh")
    assert result == ["反手需要加强", "发球在进步"]

    # Verify cache was written
    for text, expected_zh in zip(texts, result):
        row = conn.execute(
            "SELECT translated_text FROM translations WHERE source_hash = ? AND target_lang = ?",
            (_hash(text), "zh"),
        ).fetchone()
        assert row is not None
        assert row["translated_text"] == expected_zh


def test_translate_batch_partial_cache(conn, monkeypatch):
    """Only uncached texts are sent to Qwen; cached ones use the stored value."""
    from app.translate import translate_batch

    # Pre-populate one text in cache
    conn.execute(
        "INSERT INTO translations (source_hash, target_lang, source_text, translated_text) VALUES (?, ?, ?, ?)",
        (_hash("Serve is a weapon"), "zh", "Serve is a weapon", "发球是武器"),
    )
    conn.commit()

    texts = ["Serve is a weapon", "Backhand slice long"]
    fake_response = json.dumps(["反手切削过长"])

    import app.translate as tmod
    monkeypatch.setattr(tmod.qwen, "chat", lambda *a, **kw: fake_response)

    result = translate_batch(conn, texts, "zh")
    assert result == ["发球是武器", "反手切削过长"]


def test_translate_batch_dedupes_input(conn, monkeypatch):
    """Duplicate texts in input only trigger one Qwen call for the unique text."""
    from app.translate import translate_batch

    texts = ["Good serve", "Good serve", "Weak backhand"]
    fake_response = json.dumps(["发球不错", "反手弱"])

    import app.translate as tmod
    monkeypatch.setattr(tmod.qwen, "chat", lambda *a, **kw: fake_response)

    result = translate_batch(conn, texts, "zh")
    # Both duplicates should get the same translation
    assert result[0] == result[1]
    assert len(result) == 3


def test_translate_batch_llm_failure_falls_back_to_originals(conn, monkeypatch):
    """When Qwen returns unparseable output, fall back to originals and don't cache."""
    from app.translate import translate_batch

    texts = ["Some tennis text"]

    import app.translate as tmod
    monkeypatch.setattr(tmod.qwen, "chat", lambda *a, **kw: "not valid json {{{")

    result = translate_batch(conn, texts, "zh")
    assert result == texts  # fallback to originals

    # Verify nothing was cached
    row = conn.execute(
        "SELECT COUNT(*) as cnt FROM translations WHERE source_hash = ?",
        (_hash(texts[0]),),
    ).fetchone()
    assert row["cnt"] == 0


def test_translate_batch_empty_input(conn):
    """Empty input returns empty list with no Qwen call."""
    from app.translate import translate_batch

    result = translate_batch(conn, [], "zh")
    assert result == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && python -m pytest tests/test_translate.py -v`
Expected: all fail with `ModuleNotFoundError: No module named 'app.translate'`

- [ ] **Step 3: Commit**

```bash
git add backend/tests/test_translate.py
git commit -m "test: add translate_batch unit tests (TDD, all failing)"
```

---

### Task 4: Implement `translate_batch` module

**Files:**
- Create: `backend/app/translate.py`

**Interfaces:**
- Consumes: `qwen.chat(prompt, *, system=None, model=None, thinking=False) -> str`, `qwen.render_prompt(name, **context) -> str`, `config.QWEN_CHAT_MODEL`
- Produces: `translate_batch(conn: sqlite3.Connection, texts: list[str], target: str) -> list[str]`

- [ ] **Step 1: Write the module**

```python
"""Batch translation with SQLite cache.

Translations are a pure derived view — the cache can be wiped anytime and
will be repopulated on the next read. 'en' is always an identity passthrough.
"""

import hashlib
import json
import re
import sqlite3

from . import config, qwen


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _parse_json_array(raw: str) -> list[str] | None:
    """Parse a JSON array from LLM output, stripping code fences if present."""
    text = raw.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(data, list) and all(isinstance(item, str) for item in data):
        return data
    return None


def translate_batch(
    conn: sqlite3.Connection, texts: list[str], target: str
) -> list[str]:
    """Translate a batch of English texts, returning same-length/order results.

    Args:
        conn: SQLite connection for cache read/write.
        texts: English source strings to translate.
        target: 'zh' for Chinese, 'en' for identity passthrough.

    Returns:
        Translated strings in the same order as `texts`. On LLM failure,
        originals are returned (never blank) and no cache is written.
    """
    if target == "en" or len(texts) == 0:
        return list(texts)

    # Dedupe while preserving positions
    unique_texts = list(dict.fromkeys(texts))  # order-preserving dedup
    cache_map: dict[str, str] = {}

    # 1. Look up cache
    uncached: list[str] = []
    for text in unique_texts:
        row = conn.execute(
            "SELECT translated_text FROM translations WHERE source_hash = ? AND target_lang = ?",
            (_hash(text), target),
        ).fetchone()
        if row:
            cache_map[text] = row["translated_text"]
        else:
            uncached.append(text)

    # 2. Translate cache misses
    if uncached:
        system = qwen.render_prompt("translate_system.jinja", target="Chinese")
        prompt = json.dumps(uncached, ensure_ascii=False)
        try:
            raw = qwen.chat(prompt, system=system, model=config.QWEN_CHAT_MODEL, thinking=False)
            results = _parse_json_array(raw)
            if results is None or len(results) != len(uncached):
                # Parse failure or length mismatch — fall back to originals
                return list(texts)
        except Exception:
            return list(texts)

        # 3. Write cache
        for source, translated in zip(uncached, results):
            conn.execute(
                "INSERT OR IGNORE INTO translations (source_hash, target_lang, source_text, translated_text) VALUES (?, ?, ?, ?)",
                (_hash(source), target, source, translated),
            )
            cache_map[source] = translated

    # 4. Align to original order (with duplicates)
    return [cache_map.get(t, t) for t in texts]
```

- [ ] **Step 2: Run unit tests to verify they pass**

Run: `cd backend && python -m pytest tests/test_translate.py -v`
Expected: all 7 tests PASS

- [ ] **Step 3: Commit**

```bash
git add backend/app/translate.py
git commit -m "feat: add translate_batch with SQLite cache and Qwen integration"
```

---

### Task 5: Write `POST /api/translate` API tests (TDD)

**Files:**
- Create: `backend/tests/test_translate_api.py`

**Interfaces:**
- Consumes: `POST /api/translate` route (not yet written)
- Produces: tests that define the API contract

- [ ] **Step 1: Write the API test file**

```python
"""API tests for POST /api/translate. Qwen calls faked at the qwen.chat seam."""

import json

from app import qwen


FAKE_TRANSLATIONS = json.dumps(["反手切削过长", "发球在进步"])


def test_translate_api_happy_path(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", lambda *a, **kw: FAKE_TRANSLATIONS)

    resp = client.post(
        "/api/translate",
        json={"texts": ["Backhand slice long", "Serve is improving"], "target": "zh"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["translations"] == ["反手切削过长", "发球在进步"]


def test_translate_api_en_passthrough(client):
    """EN target returns originals unchanged, no Qwen call needed."""
    texts = ["Backhand slice long", "Serve is improving"]
    resp = client.post(
        "/api/translate",
        json={"texts": texts, "target": "en"},
    )
    assert resp.status_code == 200
    assert resp.json()["translations"] == texts


def test_translate_api_empty_texts(client):
    resp = client.post(
        "/api/translate",
        json={"texts": [], "target": "zh"},
    )
    assert resp.status_code == 200
    assert resp.json()["translations"] == []


def test_translate_api_cache_hit_after_first_call(client, monkeypatch):
    """Second call with same texts hits cache, no Qwen call."""
    call_count = 0

    def counting_chat(*a, **kw):
        nonlocal call_count
        call_count += 1
        return FAKE_TRANSLATIONS

    monkeypatch.setattr(qwen, "chat", counting_chat)

    texts = ["Backhand slice long", "Serve is improving"]
    # First call
    r1 = client.post("/api/translate", json={"texts": texts, "target": "zh"})
    assert r1.status_code == 200
    assert call_count == 1

    # Second call — same texts, should hit cache
    r2 = client.post("/api/translate", json={"texts": texts, "target": "zh"})
    assert r2.status_code == 200
    assert r2.json()["translations"] == r1.json()["translations"]
    # Qwen should NOT be called again
    assert call_count == 1


def test_translate_api_missing_target(client):
    resp = client.post(
        "/api/translate",
        json={"texts": ["hello"]},
    )
    assert resp.status_code == 422  # Pydantic validation error


@pytest.mark.live
def test_live_translate_api(client):
    """End-to-end translation with real Qwen."""
    resp = client.post(
        "/api/translate",
        json={"texts": ["Your backhand slice is a weapon."], "target": "zh"},
    )
    assert resp.status_code == 200
    translations = resp.json()["translations"]
    assert len(translations) == 1
    assert len(translations[0]) > 0  # non-empty translation
    assert translations[0] != "Your backhand slice is a weapon."  # actually translated
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && python -m pytest tests/test_translate_api.py -v -m "not live"`
Expected: 5 tests fail with 405 Method Not Allowed or 404 Not Found

- [ ] **Step 3: Commit**

```bash
git add backend/tests/test_translate_api.py
git commit -m "test: add POST /api/translate API tests (TDD, all failing)"
```

---

### Task 6: Add `POST /api/translate` route

**Files:**
- Modify: `backend/app/main.py`

**Interfaces:**
- Consumes: `translate_batch(conn, texts, target)` from `app.translate`
- Produces: `POST /api/translate` endpoint accepting `{"texts": string[], "target": "zh" | "en"}` returning `{"translations": string[]}`

- [ ] **Step 1: Add the import**

Add to the imports at the top of `main.py` (after line 15):

```python
from . import config, db, ingest, qwen, translate
```

- [ ] **Step 2: Add the Pydantic model and route**

Add after the `SessionIn` model (after line 75) and before the `/api/sessions` POST route (before line 78):

```python
class TranslateIn(BaseModel):
    texts: list[str]
    target: str  # 'zh' | 'en'


@app.post("/api/translate")
def translate_endpoint(body: TranslateIn, conn: sqlite3.Connection = Depends(db.get_db)):
    """Batch-translate English AI content to the target language.

    'en' is an identity passthrough (no model call). 'zh' translates via
    Qwen with a SQLite cache. Translation failures fall back to originals.
    """
    if body.target not in ("en", "zh"):
        raise HTTPException(status_code=422, detail="target must be 'en' or 'zh'")
    return {"translations": translate.translate_batch(conn, body.texts, body.target)}
```

- [ ] **Step 3: Run API tests to verify they pass**

Run: `cd backend && python -m pytest tests/test_translate_api.py -v -m "not live"`
Expected: all 5 tests PASS

- [ ] **Step 4: Run all existing tests to check for regressions**

Run: `cd backend && python -m pytest -v -m "not live"`
Expected: all existing tests still PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/main.py
git commit -m "feat: add POST /api/translate endpoint with batch translation"
```

---

### Task 7: Create `LangContext` with `useTranslated` hook

**Files:**
- Create: `frontend/src/LangContext.tsx`

**Interfaces:**
- Produces:
  - `LangContext` — React Context with `{ lang: 'en' | 'zh', setLang: (l: 'en' | 'zh') => void }`
  - `LangProvider` — wraps children, reads/writes `localStorage` key `rally-lang`, default `'en'`
  - `useLang()` — returns the context value
  - `useTranslated(texts: string[]): string[]` — returns translated texts when `lang === 'zh'`, originals when `'en'`; uses a module-level `Map<string, string>` keyed by `${hash}|zh` for dedup; fetches uncached texts in one batch via `POST /api/translate`

- [ ] **Step 1: Write the `LangContext.tsx` file**

```tsx
import { createContext, useCallback, useContext, useEffect, useState } from 'react'

type Lang = 'en' | 'zh'

interface LangContextValue {
  lang: Lang
  setLang: (l: Lang) => void
}

const LangContext = createContext<LangContextValue>({
  lang: 'en',
  setLang: () => {},
})

const STORAGE_KEY = 'rally-lang'

function readStoredLang(): Lang {
  try {
    const v = localStorage.getItem(STORAGE_KEY)
    if (v === 'en' || v === 'zh') return v
  } catch {
    /* localStorage unavailable */
  }
  return 'en'
}

export function LangProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Lang>(readStoredLang)

  const setLang = useCallback((l: Lang) => {
    setLangState(l)
    try {
      localStorage.setItem(STORAGE_KEY, l)
    } catch {
      /* ignore */
    }
  }, [])

  return (
    <LangContext.Provider value={{ lang, setLang }}>
      {children}
    </LangContext.Provider>
  )
}

export function useLang() {
  return useContext(LangContext)
}

// Module-level translation cache: key = `${hash}|zh`, value = translated text.
// Survives re-renders and component unmounts; cleared on page reload.
const _cache = new Map<string, string>()

async function hashText(text: string): Promise<string> {
  const encoder = new TextEncoder()
  const data = encoder.encode(text)
  const hashBuffer = await crypto.subtle.digest('SHA-256', data)
  const hashArray = Array.from(new Uint8Array(hashBuffer))
  return hashArray.map((b) => b.toString(16).padStart(2, '0')).join('')
}

/**
 * Hook: translate a batch of English strings to the current language.
 *
 * When lang === 'en', returns texts unchanged with no network call.
 * When lang === 'zh', returns cached translations where available, falling
 * back to originals while a batch POST /api/translate resolves. Never blanks
 * the UI — originals show until (and unless) a translation arrives.
 */
export function useTranslated(texts: string[]): string[] {
  const { lang } = useLang()
  const [translations, setTranslations] = useState<Record<string, string>>({})

  useEffect(() => {
    if (lang === 'en' || texts.length === 0) return

    let cancelled = false
    const uncached: string[] = []
    const uncachedIndices: number[] = []
    const result: string[] = [...texts] // start with originals

    // Check cache for each text
    texts.forEach((text, i) => {
      const cacheKey = `${text}|zh`
      const cached = _cache.get(cacheKey)
      if (cached !== undefined) {
        result[i] = cached
      } else {
        uncached.push(text)
        uncachedIndices.push(i)
      }
    })

    // If everything was cached, apply immediately
    if (uncached.length === 0) {
      const map: Record<string, string> = {}
      texts.forEach((text, i) => {
        map[String(i)] = result[i]
      })
      setTranslations(map)
      return
    }

    // Fetch uncached texts
    fetch('/api/translate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ texts: uncached, target: 'zh' }),
    })
      .then((r) => r.json())
      .then((data) => {
        if (cancelled) return
        const arrived: string[] = data.translations || []
        uncached.forEach((text, j) => {
          const translated = arrived[j] ?? text
          _cache.set(`${text}|zh`, translated)
          result[uncachedIndices[j]] = translated
        })
        const map: Record<string, string> = {}
        texts.forEach((_, i) => {
          map[String(i)] = result[i]
        })
        setTranslations(map)
      })
      .catch(() => {
        // On failure, originals stay — no action needed
      })

    return () => {
      cancelled = true
    }
  }, [lang, texts.join('\x00')]) // re-run when lang or texts content changes

  if (lang === 'en' || texts.length === 0) return texts

  // Return translations where available, falling back to originals
  return texts.map((text, i) => translations[String(i)] ?? text)
}
```

- [ ] **Step 2: Verify the file compiles**

Run: `cd frontend && npx tsc --noEmit src/LangContext.tsx`
Expected: no errors

- [ ] **Step 3: Commit**

```bash
git add frontend/src/LangContext.tsx
git commit -m "feat: add LangContext with useTranslated hook and module-level cache"
```

---

### Task 8: Add Chinese static label maps to types.ts

**Files:**
- Modify: `frontend/src/types.ts`

**Interfaces:**
- Produces: Chinese static maps for all fixed labels, and updated label functions that accept optional `lang` parameter

- [ ] **Step 1: Add Chinese dimension/framework/tag/band label maps**

Add after the existing `DIM_LABEL` map (after line 117):

```ts
// Chinese (ZH) label maps for bilingual toggle.
const DIM_LABEL_ZH: Record<string, string> = {
  forehand: '正手',
  backhand: '反手',
  slice: '切削',
  volley: '截击',
  serve: '发球',
  competition: '比赛',
  general: '综合',
}

const FRAMEWORK_LABEL_ZH: Record<string, string> = {
  trunk_stability: '躯干稳定性',
  kinetic_chain: '动力链',
  footwork_positioning: '步法与站位',
  contact_timing: '触球与时机',
  serve_mechanics: '发球力学',
}

const BAND_LABEL_ZH: Record<string, string> = {
  consolidated: '稳定',
  improving: '改善中',
  weakness: '薄弱',
  regressed: '退步',
}

const TAG_LABEL_ZH: Record<string, string> = {
  new: '新',
  reinforced: '加强',
  improving: '改善',
  resolving: '好转',
  resolved: '已解决',
  relapsed: '复发',
  reactivated: '重新激活',
  fading: '消退',
  faded: '已消退',
}
```

- [ ] **Step 2: Update label functions to accept optional `lang` parameter**

Replace the existing `dimLabel`, `frameworkLabel`, `conceptLabel`, `bandLabel`, `bandColor` functions (lines 126-152) with language-aware versions:

```ts
export type Lang = 'en' | 'zh'

export const dimLabel = (d: string, lang: Lang = 'en') =>
  lang === 'zh' ? (DIM_LABEL_ZH[d] ?? d) : (DIM_LABEL[d] ?? d.charAt(0).toUpperCase() + d.slice(1))

export const frameworkLabel = (f: string, lang: Lang = 'en') =>
  lang === 'zh'
    ? (FRAMEWORK_LABEL_ZH[f] ?? f.replace(/_/g, ' '))
    : (FRAMEWORK_LABEL[f] ?? f.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase()))

export const conceptLabel = (c: string, lang: Lang = 'en') =>
  lang === 'zh' ? c.replace(/_/g, ' ') : c.replace(/_/g, ' ').replace(/^\w/, (ch) => ch.toUpperCase())

export const bandLabel = (band: string, lang: Lang = 'en') =>
  lang === 'zh' ? (BAND_LABEL_ZH[band] ?? band) : band.charAt(0).toUpperCase() + band.slice(1)

export const tagLabel = (tag: string, lang: Lang = 'en') =>
  lang === 'zh' ? (TAG_LABEL_ZH[tag] ?? tag) : (TAG_STYLE[tag]?.label ?? tag)
```

- [ ] **Step 3: Update `TAG_STYLE` to include a `labelZh` field**

For each tag entry in `TAG_STYLE` (lines 170-180), add a `labelZh` property:

```ts
export const TAG_STYLE: Record<string, { label: string; labelZh: string; ink: string; bg: string }> = {
  new: { label: 'new', labelZh: '新', ink: '#3a5fc4', bg: '#eaeff8' },
  reinforced: { label: 'strengthened', labelZh: '加强', ink: '#3f8a5e', bg: '#edf4ee' },
  improving: { label: 'improving', labelZh: '改善', ink: '#3f8a5e', bg: '#edf4ee' },
  resolving: { label: 'resolving', labelZh: '好转', ink: '#3f8a5e', bg: '#edf4ee' },
  resolved: { label: 'resolved', labelZh: '已解决', ink: '#3f8a5e', bg: '#e6f1ea' },
  relapsed: { label: 'relapsed', labelZh: '复发', ink: '#b0553f', bg: '#f6e7e1' },
  reactivated: { label: 'reactivated', labelZh: '重新激活', ink: '#b07a3f', bg: '#f4ecdf' },
  fading: { label: 'fading', labelZh: '消退', ink: '#9a8757', bg: '#f4efe2' },
  faded: { label: 'faded', labelZh: '已消退', ink: '#a8a29e', bg: '#f0ece4' },
}
```

- [ ] **Step 4: Verify compilation**

Run: `cd frontend && npx tsc --noEmit`
Expected: no TypeScript errors (existing call sites still work since `lang` defaults to `'en'`)

- [ ] **Step 5: Commit**

```bash
git add frontend/src/types.ts
git commit -m "feat: add Chinese static label maps and language-aware label functions"
```

---

### Task 9: Wire translation into App.tsx (header toggle + BriefingCard + static labels)

**Files:**
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- Consumes: `LangProvider`, `useLang`, `useTranslated` from `./LangContext`; `Lang` type from `./types`; `dimLabel`, `frameworkLabel`, `tagLabel` with `lang` param
- Produces: `EN / 中` toggle in header, translated `briefing.content`, all static labels switch language

- [ ] **Step 1: Add imports**

In `frontend/src/App.tsx`, replace the import from `./types` (line 4) with:

```tsx
import type { Lang } from './types'
import { DIFF_ORDER, TAG_STYLE, dimLabel, frameworkLabel, tagLabel } from './types'
```

Add after line 1:

```tsx
import { LangProvider, useLang, useTranslated } from './LangContext'
```

- [ ] **Step 2: Wrap the App in `LangProvider`**

Change `export default function App()` on line 88 to:

```tsx
function AppInner() {
```

Then add at the end of the file (after the closing `}` of `AppInner`):

```tsx
export default function App() {
  return (
    <LangProvider>
      <AppInner />
    </LangProvider>
  )
}
```

- [ ] **Step 3: Add the `Header` component with toggle**

Replace the inline `<header>` JSX (lines 229-235) with:

```tsx
function Header() {
  const { lang, setLang } = useLang()
  return (
    <header className="rise flex items-end justify-between">
      <div>
        <h1 className="display">Rally</h1>
        <p className="caption mt-1.5">
          {lang === 'zh' ? '你的网球比赛，被记住。' : 'Your tennis game, remembered.'}
        </p>
      </div>
      <div className="flex items-center gap-3">
        <button
          onClick={() => setLang(lang === 'en' ? 'zh' : 'en')}
          className="chip rounded-md px-2.5 py-1 text-[13px] font-semibold transition-colors"
          style={{
            border: '1px solid var(--line)',
            color: 'var(--muted)',
            background: 'transparent',
          }}
          aria-label={lang === 'en' ? 'Switch to Chinese' : '切换到英文'}
        >
          {lang === 'en' ? '中' : 'EN'}
        </button>
        <div className="eyebrow hidden sm:block">
          {lang === 'zh' ? '记忆优先教练' : 'memory-first coach'}
        </div>
      </div>
    </header>
  )
}
```

Then use `<Header />` in the JSX where the old `<header>` was.

- [ ] **Step 4: Update `BriefingCard` with translation and static labels**

Replace the `BriefingCard` function (lines 42-86) with:

```tsx
function BriefingCard({ briefing, onRefresh, busy }: { briefing: Briefing; onRefresh: () => void; busy: boolean }) {
  const { lang } = useLang()
  const [translatedContent] = useTranslated([briefing.content])
  const g = briefing.grounded_in
  return (
    <section
      className="card p-6 rise"
      style={{ animationDelay: '180ms', background: 'linear-gradient(180deg,#f0f6f1,#fbf8f2 60%)', borderColor: '#d9e7dd' }}
    >
      <div className="flex items-center justify-between">
        <div className="eyebrow" style={{ color: 'var(--green)' }}>
          {lang === 'zh' ? '下次训练前' : 'Before your next session'}
        </div>
        <button onClick={onRefresh} disabled={busy} className="chip disabled:opacity-50" style={{ color: 'var(--muted)', fontWeight: 500 }}>
          {busy ? (lang === 'zh' ? '写作中…' : 'writing…') : (lang === 'zh' ? '↻ 刷新' : '↻ refresh')}
        </button>
      </div>
      <h2 className="heading mt-1" style={{ color: 'var(--ink)' }}>
        {lang === 'zh' ? '简报' : 'Briefing'}
      </h2>
      <p className="body mt-1.5 whitespace-pre-wrap">{translatedContent}</p>
      <div className="flex flex-wrap gap-2 mt-4">
        {g.focus?.framework && (
          <span className="chip text-white px-2.5 py-1 rounded-full" style={{ background: 'var(--green)' }}>
            {lang === 'zh' ? '重点：' : 'focus: '}{frameworkLabel(g.focus.framework.framework, lang)}
          </span>
        )}
        {g.focus?.stroke && (
          <span className="chip px-2.5 py-1 rounded-full" style={{ background: '#fff', border: '1px solid #d9e7dd', color: 'var(--green)' }}>
            {lang === 'zh' ? '技术：' : 'stroke: '}{dimLabel(g.focus.stroke.dimension, lang)}
          </span>
        )}
        {(g.patterns?.active ?? []).slice(0, 2).map((p, i) => (
          <span key={`p${i}`} className="chip px-2.5 py-1 rounded-full" style={{ background: '#fff', border: '1px solid #d9e7dd', color: '#3f8a5e' }}>
            {dimLabel(p.dimension, lang)} ×{p.seen}
          </span>
        ))}
        {g.scores
          .filter((s) => s.delta !== 0)
          .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta))
          .slice(0, 3)
          .map((s) => (
            <span key={s.dimension} className="chip px-2.5 py-1 rounded-full" style={{ background: '#fff', border: '1px solid var(--line)', color: 'var(--muted)' }}>
              {dimLabel(s.dimension, lang)} {s.score}
              {s.delta > 0 ? '↑' : '↓'}
            </span>
          ))}
      </div>
    </section>
  )
}
```

- [ ] **Step 5: Update the briefing placeholder card (no briefing yet)**

Replace the placeholder section (lines 249-265) with language-aware text:

```tsx
{briefing ? (
  <BriefingCard briefing={briefing} onRefresh={genBriefing} busy={briefingBusy} />
) : (
  <section className="card p-6 rise" style={{ animationDelay: '180ms' }}>
    <div className="eyebrow" style={{ color: 'var(--green)' }}>
      {lang === 'zh' ? '下次训练前' : 'Before your next session'}
    </div>
    <h2 className="heading mt-1">{lang === 'zh' ? '简报' : 'Briefing'}</h2>
    <p className="caption mt-1">
      {lang === 'zh'
        ? '尚无简报 — Rally 会根据你的当前记忆（热门模式、得分、重点）生成一份。登录训练后会自动出现，或现在生成。'
        : 'No briefing yet — Rally writes one from your current memory (top patterns, scores, focus). It appears automatically after you log a session, or generate one now.'}
    </p>
    <button
      onClick={genBriefing}
      disabled={briefingBusy}
      className="mt-3 rounded-lg px-4 py-2 text-[13px] font-semibold text-white disabled:opacity-40"
      style={{ background: 'var(--green)' }}
    >
      {briefingBusy ? (lang === 'zh' ? '写作中…' : 'Writing…') : (lang === 'zh' ? '生成简报' : 'Generate briefing')}
    </button>
  </section>
)}
```

Note: this block is inside `AppInner` which now needs `const { lang } = useLang()` at the top.

- [ ] **Step 6: Add `useLang` to `AppInner`**

Add after the existing state declarations (after line 107):

```tsx
const { lang } = useLang()
```

- [ ] **Step 7: Update the Log a Session section with static labels**

Replace the log session section (lines 268-423) with language-aware text. Key changes:

```tsx
<h2 className="heading">{lang === 'zh' ? '记录训练' : 'Log a Session'}</h2>
<p className="caption mt-0.5">
  {lang === 'zh'
    ? '记下你练习的内容。Rally 会读懂细节。'
    : 'Jot down what you worked on. Rally reads between the lines.'}
</p>
```

Mode toggle buttons (line 275-288):
```tsx
{lang === 'zh' ? '文字记录' : 'Text note'}
{lang === 'zh' ? '视频片段' : 'Video clip'}
```

Text mode placeholder (line 296):
```tsx
placeholder={lang === 'zh'
  ? '和 Alex 打了 2 小时。反手切削被压深时总是飘长。发球感觉很好 — 大概 6 个 Ace。'
  : 'Played 2h with Alex. Backhand slice kept sailing long whenever he pushed me deep. Serve felt great — maybe 6 aces.'}
```

Submit button (line 314):
```tsx
{submitting ? (lang === 'zh' ? 'Rally 正在阅读…' : 'Rally is reading…') : (lang === 'zh' ? '添加记录' : 'Add log')}
```

Clip mode labels:
```tsx
{lang === 'zh' ? '选择片段' : 'Choose clip'}
{lang === 'zh' ? '未选择片段' : 'No clip chosen'}
{lang === 'zh' ? '网球片段 · mp4/mov · ≤ 60s · ≤ 100 MB · 480–2560px · Rally 约 2 帧/秒采样' : 'Tennis clip · mp4/mov · ≤ 60s · ≤ 100 MB · 480–2560px · Rally samples ~2 frames/sec'}
{lang === 'zh' ? '…或粘贴公开的 https://…/clip.mp4 链接' : '…or paste a public https://…/clip.mp4 URL'}
{lang === 'zh' ? 'Rally 正在观看…' : 'Rally is watching…'}
```

Duplicate prompt (lines 399-423):
```tsx
{lang === 'zh'
  ? `这条记录与你已记录的${dupPrompt.length > 1 ? '多个' : '一个'}训练完全相同（${dupPrompt.map((d) => d.played_at ?? d.created_at.slice(0, 10)).join(', ')}）。仍然记录？`
  : `This looks identical to ${dupPrompt.length > 1 ? 'sessions' : 'a session'} you already logged (${dupPrompt.map((d) => d.played_at ?? d.created_at.slice(0, 10)).join(', ')}). Log it anyway?`}
```
```tsx
{lang === 'zh' ? '仍然记录' : 'Log anyway'}
{lang === 'zh' ? '取消' : 'Dismiss'}
```

- [ ] **Step 8: Update the footer**

Replace the footer text (line 433):

```tsx
<span className="eyebrow">
  {lang === 'zh'
    ? 'Rally · 第 1 次训练给出通用建议 · 第 8 次训练了解你的打法'
    : 'Rally · session 1 gives generic tips · session 8 knows your game'}
</span>
```

- [ ] **Step 9: Update `formatDiff` with static labels**

Replace `formatDiff` (lines 9-14) to accept a `lang` parameter:

```tsx
function formatDiff(d: Record<string, number>, lang: Lang): string {
  const parts = DIFF_ORDER.filter((k) => d[k]).map((k) => `${d[k]} ${tagLabel(k, lang)}`)
  return parts.length
    ? (lang === 'zh'
        ? `Rally 更新了笔记 — ${parts.join(' · ')}`
        : `Rally updated its notes — ${parts.join(' · ')}`)
    : (lang === 'zh' ? '已记录。本次无记忆变化。' : 'Logged. No memory change this time.')
}
```

Then update the caller (line 140): `setBanner(formatDiff((await cons.json()).diff, lang))`

- [ ] **Step 10: Verify the build**

Run: `cd frontend && npx tsc --noEmit`
Expected: no TypeScript errors

- [ ] **Step 11: Commit**

```bash
git add frontend/src/App.tsx
git commit -m "feat: add EN/中 toggle, BriefingCard translation, and all static labels to App"
```

---

### Task 10: Wire translation into ScoutReport (batched + static labels)

**Files:**
- Modify: `frontend/src/components/ScoutReport.tsx`

**Interfaces:**
- Consumes: `useTranslated`, `useLang` from `../LangContext`; `dimLabel`, `conceptLabel`, `tagLabel` with `lang` param
- Produces: `ScoutReport` batches all `pattern.statement` strings into one `useTranslated` call, passes `Map<string, string>` to each `PatternCard`; all static labels switch language

- [ ] **Step 1: Add import to ScoutReport.tsx**

In `frontend/src/components/ScoutReport.tsx`, replace the import (line 1-3) with:

```tsx
import { useLang } from '../LangContext'
import { useTranslated } from '../LangContext'
```

- [ ] **Step 2: Update `PatternCard` to accept translations map and language**

Replace the `PatternCard` component (lines 5-40) with:

```tsx
function PatternCard({ p, tx, lang }: { p: Pattern; tx: Map<string, string>; lang: Lang }) {
  const statement = tx.get(p.statement) ?? p.statement
  const tag = TAG_STYLE[p.tag] ?? TAG_STYLE.new
  const pct = Math.round(p.severity * 100)
  const faded = p.status === 'faded'
  const isRelapsed = p.tag === 'relapsed'

  return (
    <div
      className="rounded-xl p-4"
      style={{
        border: '1px solid var(--line)',
        borderLeft: isRelapsed ? '3px solid var(--clay)' : '1px solid var(--line)',
        opacity: faded ? 0.6 : 1,
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <p className="body font-medium leading-snug">{statement}</p>
        <span
          className="chip shrink-0"
          style={{ color: tag.ink, background: tag.bg, padding: '3px 8px', borderRadius: 6 }}
        >
          {lang === 'zh' ? tag.labelZh : tag.label}
        </span>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <div className="flex-1 h-1.5 rounded-full overflow-hidden" style={{ background: '#efe8dc' }}>
          <div className="h-full rounded-full grow-bar" style={{ width: `${pct}%`, background: tag.ink }} />
        </div>
        <div className="chip tabular-nums" style={{ color: 'var(--faint)', fontWeight: 500 }}>{pct}%</div>
      </div>
      <div className="mt-2 chip" style={{ color: 'var(--faint)', fontWeight: 500 }}>
        {dimLabel(p.dimension, lang)} · {lang === 'zh' ? '出现' : 'seen'} {p.seen}×
        {p.concept && <> · {conceptLabel(p.concept, lang)}</>}
      </div>
    </div>
  )
}
```

Add `import type { Lang } from '../types'` to the ScoutReport imports.

- [ ] **Step 3: Update `Group` to pass `tx` and `lang` through**

Replace the `Group` component (lines 43-53) with:

```tsx
function Group({ label, patterns, tx, lang }: { label: string; patterns: Pattern[]; tx: Map<string, string>; lang: Lang }) {
  if (patterns.length === 0) return null
  return (
    <div className="space-y-3">
      <div className="eyebrow">{label} · {patterns.length}</div>
      {patterns.map((p) => (
        <PatternCard key={p.id} p={p} tx={tx} lang={lang} />
      ))}
    </div>
  )
}
```

- [ ] **Step 4: Batch all statements at the `ScoutReport` level with language**

Replace the `ScoutReport` component (lines 55-98) with:

```tsx
export default function ScoutReport({ patterns }: { patterns: Pattern[] }) {
  const { lang } = useLang()
  const [activeOnly, setActiveOnly] = useState(false)
  const active = patterns.filter((p) => p.status === 'active' || p.status === 'resolving')
  const resolved = patterns.filter((p) => p.status === 'resolved')
  const faded = patterns.filter((p) => p.status === 'faded')
  const meta = lang === 'zh'
    ? `${active.length} 活跃 · ${resolved.length} 已解决 · ${faded.length} 已消退`
    : `${active.length} active · ${resolved.length} resolved · ${faded.length} faded`

  // Batch all pattern statements into one translation call.
  const allStatements = patterns.map((p) => p.statement)
  const translatedStatements = useTranslated(allStatements)
  const tx = new Map(patterns.map((p, i) => [p.statement, translatedStatements[i]]))

  return (
    <div className="card p-6 rise flex flex-col lg:h-full lg:min-h-0" style={{ animationDelay: '240ms' }}>
      <div className="flex items-start justify-between gap-3 shrink-0">
        <div>
          <h2 className="heading">{lang === 'zh' ? '球探报告' : 'Scouting Report'}</h2>
          <p className="caption mt-0.5">
            {lang === 'zh' ? 'Rally 对你打法的了解' : 'what Rally knows about your game'}
          </p>
          {patterns.length > 0 && <div className="eyebrow mt-2">{meta}</div>}
        </div>
        {patterns.length > 0 && (
          <button
            onClick={() => setActiveOnly((v) => !v)}
            className="chip shrink-0 rounded-md px-2 py-1"
            style={{ border: '1px solid var(--line)', color: 'var(--muted)', fontWeight: 500 }}
          >
            {activeOnly
              ? (lang === 'zh' ? '查看全部' : 'See all')
              : (lang === 'zh' ? '仅看活跃' : 'See active only')}
          </button>
        )}
      </div>

      <div className="mt-5 space-y-5 flex-1 lg:min-h-0 overflow-y-auto pr-1 -mr-2">
        {patterns.length === 0 ? (
          <p className="caption">
            {lang === 'zh'
              ? '记录几次训练，Rally 就会开始发现你打法中的模式。'
              : 'Log a few sessions and Rally will start spotting patterns in your game.'}
          </p>
        ) : (
          <>
            <Group label={lang === 'zh' ? '活跃' : 'Active'} patterns={active} tx={tx} lang={lang} />
            {activeOnly && active.length === 0 && (
              <p className="caption">
                {lang === 'zh' ? '当前无活跃模式。' : 'No active patterns right now.'}
              </p>
            )}
            {!activeOnly && <Group label={lang === 'zh' ? '已解决' : 'Resolved'} patterns={resolved} tx={tx} lang={lang} />}
            {!activeOnly && <Group label={lang === 'zh' ? '已消退' : 'Faded'} patterns={faded} tx={tx} lang={lang} />}
          </>
        )}
      </div>
    </div>
  )
}
```

- [ ] **Step 5: Verify the build**

Run: `cd frontend && npx tsc --noEmit`
Expected: no TypeScript errors

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/ScoutReport.tsx
git commit -m "feat: wire batched translation into ScoutReport"
```

---

### Task 11: Wire translation into Journal (batched + static labels)

**Files:**
- Modify: `frontend/src/components/Journal.tsx`

**Interfaces:**
- Consumes: `useTranslated`, `useLang` from `../LangContext`; `dimLabel`, `tagLabel` with `lang` param
- Produces: `Journal` batches all observation field strings into one `useTranslated` call, passes `Map<string, string>` + `lang` downstream; all static labels switch language

- [ ] **Step 1: Add imports to Journal.tsx**

Replace the import line (line 1-2) with:

```tsx
import { useLang, useTranslated } from '../LangContext'
import type { Lang } from '../types'
import type { Consolidation, Observation, Session } from '../types'
import { DIFF_ORDER, TAG_STYLE, dimLabel, tagLabel } from '../types'
```

- [ ] **Step 2: Update `DiffTags` with language**

Replace the `DiffTags` component (lines 4-25) with:

```tsx
function DiffTags({ c, lang }: { c: Consolidation; lang: Lang }) {
  const shown = DIFF_ORDER.filter((k) => c[k] > 0)
  if (shown.length === 0) {
    return <span className="chip" style={{ color: 'var(--faint)', fontWeight: 500 }}>
      {lang === 'zh' ? '无记忆变化' : 'no memory change'}
    </span>
  }
  return (
    <div className="flex flex-wrap gap-1.5">
      {shown.map((k) => {
        const t = TAG_STYLE[k]
        return (
          <span
            key={k}
            className="chip"
            style={{ color: t.ink, background: t.bg, padding: '2px 7px', borderRadius: 5 }}
          >
            {c[k]} {lang === 'zh' ? t.labelZh : t.label}
          </span>
        )
      })}
    </div>
  )
}
```

- [ ] **Step 3: Update `ObservationLine` to accept translations map and language**

Replace the `ObservationLine` component (lines 27-43) with:

```tsx
function ObservationLine({ o, tx, lang }: { o: Observation; tx: Map<string, string>; lang: Lang }) {
  const clauses = [
    o.situation && `${lang === 'zh' ? '情境' : 'situation'}: ${tx.get(o.situation) ?? o.situation}`,
    o.outcome && `${lang === 'zh' ? '结果' : 'outcome'}: ${tx.get(o.outcome) ?? o.outcome}`,
    o.error_pattern && `${lang === 'zh' ? '错误' : 'error'}: ${tx.get(o.error_pattern) ?? o.error_pattern}`,
  ].filter(Boolean)
  return (
    <li className="caption leading-snug" style={{ color: '#5c554b' }}>
      {o.source_ref && (
        <span className="chip" style={{ color: 'var(--faint)', fontWeight: 500, marginRight: 6 }}>
          {o.source_ref}
        </span>
      )}
      <span className="font-medium">{dimLabel(o.stroke, lang)}</span>
      {clauses.length > 0 && <span> — {clauses.join('; ')}</span>}
    </li>
  )
}
```

- [ ] **Step 4: Update `Observations` to pass `tx` and `lang` through**

Replace the `Observations` component (lines 46-57) with:

```tsx
function Observations({ items, tx, lang }: { items: Observation[]; tx: Map<string, string>; lang: Lang }) {
  if (items.length === 0) return null
  return (
    <div className="mt-2">
      <p className="eyebrow mb-1">
        {lang === 'zh' ? 'Rally 注意到了' : 'what Rally noticed'}
      </p>
      <ul className="space-y-1">
        {items.map((o) => (
          <ObservationLine key={o.id} o={o} tx={tx} lang={lang} />
        ))}
      </ul>
    </div>
  )
}
```

- [ ] **Step 5: Update `JournalEntry` to pass `tx` and `lang` through**

Replace the `JournalEntry` component (lines 60-96) with:

```tsx
function JournalEntry({ s, tx, lang }: { s: Session; tx: Map<string, string>; lang: Lang }) {
  return (
    <li className="relative pl-5">
      <span
        className="absolute left-0 top-[6px] w-[7px] h-[7px] rounded-full"
        style={{ background: 'var(--green)', boxShadow: '0 0 0 3px var(--card)' }}
      />
      <div className="flex items-center justify-between gap-2">
        <time className="chip" style={{ color: 'var(--faint)', fontWeight: 500 }}>
          {s.played_at ?? s.created_at.slice(0, 10)}
        </time>
        {s.status === 'failed' && (
          <span
            className="chip"
            style={{ color: '#9a8757', background: '#f4efe2', padding: '2px 7px', borderRadius: 5 }}
          >
            {lang === 'zh' ? '已保存 · 分析待处理' : 'saved · analysis pending'}
          </span>
        )}
      </div>
      {s.source === 'video' && s.media_ref ? (
        <video
          controls
          preload="metadata"
          src={s.media_ref}
          className="mt-1.5 rounded-lg"
          style={{ width: 200, height: 112, objectFit: 'cover', background: '#000' }}
        />
      ) : (
        <p className="body leading-relaxed mt-1 whitespace-pre-wrap" style={{ color: '#5c554b' }}>
          {s.raw_note}
        </p>
      )}
      {s.source === 'video' && <Observations items={s.observations} tx={tx} lang={lang} />}
      <div className="mt-2">{s.consolidation && <DiffTags c={s.consolidation} lang={lang} />}</div>
    </li>
  )
}
```

- [ ] **Step 6: Batch all observation fields at the `Journal` level with language**

Replace the `Journal` component (lines 99-128) with:

```tsx
export default function Journal({ sessions }: { sessions: Session[] }) {
  const { lang } = useLang()

  // Collect all observation fields from video sessions only.
  const obsFields: string[] = []
  for (const s of sessions) {
    if (s.source === 'video') {
      for (const o of s.observations) {
        if (o.situation) obsFields.push(o.situation)
        if (o.outcome) obsFields.push(o.outcome)
        if (o.error_pattern) obsFields.push(o.error_pattern)
      }
    }
  }
  const translated = useTranslated(obsFields)
  const tx = new Map(obsFields.map((src, i) => [src, translated[i]]))

  return (
    <div className="card p-6 rise flex flex-col lg:h-full lg:min-h-0" style={{ animationDelay: '320ms' }}>
      <div className="flex items-baseline justify-between gap-3 shrink-0">
        <div>
          <h2 className="heading">{lang === 'zh' ? '日志' : 'Journal'}</h2>
          <p className="caption mt-0.5">
            {lang === 'zh' ? '你的笔记，以及 Rally 每次注意到的内容' : 'your notes, and what Rally noticed each time'}
          </p>
        </div>
        {sessions.length > 0 && (
          <div className="eyebrow shrink-0">
            {sessions.length} {lang === 'zh' ? '条' : (sessions.length === 1 ? 'entry' : 'entries')}
          </div>
        )}
      </div>

      <div className="mt-5 flex-1 lg:min-h-0 overflow-y-auto pr-1 -mr-2">
        {sessions.length === 0 ? (
          <p className="caption">
            {lang === 'zh'
              ? '尚无训练记录 — 记录你的第一次训练以开始。'
              : 'No sessions yet — log your first one to start the record.'}
          </p>
        ) : (
          <ul className="space-y-5" style={{ borderLeft: '1px solid var(--line)', marginLeft: '3px' }}>
            {sessions.map((s) => (
              <JournalEntry key={s.id} s={s} tx={tx} lang={lang} />
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
```

- [ ] **Step 7: Verify the build**

Run: `cd frontend && npx tsc --noEmit`
Expected: no TypeScript errors

- [ ] **Step 8: Commit**

```bash
git add frontend/src/components/Journal.tsx
git commit -m "feat: wire batched translation and static labels into Journal"
```

---

### Task 12: Wire static labels into Dashboard

**Files:**
- Modify: `frontend/src/components/Dashboard.tsx`

**Interfaces:**
- Consumes: `useLang` from `../LangContext`; `dimLabel`, `frameworkLabel`, `conceptLabel`, `bandLabel` with `lang` param
- Produces: All static labels in Dashboard switch language (radar vertices, framework rows, focus, headings)

- [ ] **Step 1: Add import to Dashboard.tsx**

Replace the import block (lines 1-5) with:

```tsx
import { useState } from 'react'
import { useLang } from '../LangContext'
import type { Dim, Focus, Framework, Scores } from '../types'
import {
  DIM_ORDER, bandColor, bandLabel, conceptLabel, deltaColor, deltaStr, dimLabel, frameworkLabel,
} from '../types'
```

- [ ] **Step 2: Update `Radar` to accept language**

Replace the `Radar` function signature (line 18) and the vertex label rendering (lines 50-51):

```tsx
function Radar({ dims, lang }: { dims: Dim[]; lang: 'en' | 'zh' }) {
```

Change line 51 from:
```tsx
<tspan x={x} dy="-0.5em" className="radar-label">{dimLabel(name)}</tspan>
```
To:
```tsx
<tspan x={x} dy="-0.5em" className="radar-label">{dimLabel(name, lang)}</tspan>
```

- [ ] **Step 3: Update `BandChip` to accept language**

Replace the `BandChip` component (lines 93-101) with:

```tsx
function BandChip({ band, lang }: { band: string; lang: 'en' | 'zh' }) {
  return (
    <span
      className="chip shrink-0"
      style={{ color: bandColor(band), background: '#00000008', padding: '2px 7px', borderRadius: 6 }}
    >
      {bandLabel(band, lang)}
    </span>
  )
}
```

- [ ] **Step 4: Update `FrameworkRow` to accept language**

Replace the `FrameworkRow` function signature (line 106) and body with:

```tsx
function FrameworkRow({ f, lang }: { f: Framework; lang: 'en' | 'zh' }) {
  const [open, setOpen] = useState(false)
  const color = bandColor(f.band)
  const hasConcepts = f.concepts.length > 0

  return (
    <div>
      <button
        type="button"
        onClick={() => hasConcepts && setOpen((v) => !v)}
        className="w-full text-left"
        style={{ cursor: hasConcepts ? 'pointer' : 'default' }}
        aria-expanded={open}
      >
        <div className="flex items-center gap-2">
          <span className="body font-medium flex-1 truncate">{frameworkLabel(f.framework, lang)}</span>
          {hasConcepts ? <BandChip band={f.band} lang={lang} /> : (
            <span className="chip" style={{ color: 'var(--faint)', fontWeight: 500 }}>
              {lang === 'zh' ? '尚无概念' : 'no concepts yet'}
            </span>
          )}
          {hasConcepts && (
            <span className="chip w-3 text-center" style={{ color: 'var(--faint)' }}>
              {open ? '▾' : '▸'}
            </span>
          )}
        </div>
        <div className="mt-1.5 flex items-center gap-3">
          <div className="flex-1 h-2 rounded-full overflow-hidden" style={{ background: '#efe8dc' }}>
            <div className="h-full rounded-full grow-bar" style={{ width: `${f.health}%`, background: color }} />
          </div>
          <div className="shrink-0 text-right mono tabular-nums whitespace-nowrap" style={{ minWidth: 68 }}>
            <span className="body font-medium">{f.health.toFixed(0)}</span>
            <span className="ml-1.5 chip" style={{ color: deltaColor(f.trend) }}>
              {deltaStr(f.trend)}
            </span>
          </div>
        </div>
      </button>

      {open && hasConcepts && (
        <div className="mt-2 ml-1 pl-3 space-y-1.5" style={{ borderLeft: '1px solid var(--line)' }}>
          {f.concepts.map((c) => (
            <div key={c.label} className="flex items-center gap-2">
              <span className="caption flex-1 truncate">{conceptLabel(c.label, lang)}</span>
              <span className="chip" style={{ color: bandColor(c.valence_state) }}>
                {bandLabel(c.valence_state, lang)}
              </span>
              <span className="chip tabular-nums" style={{ color: 'var(--faint)', fontWeight: 500, minWidth: 26 }}>
                {c.severity.toFixed(2)}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
```

- [ ] **Step 5: Update `CurrentFocus` to accept language**

Replace the `CurrentFocus` function signature (line 165) and body with:

```tsx
function CurrentFocus({ focus, lang }: { focus: Focus | null; lang: 'en' | 'zh' }) {
  const hasFocus = focus?.framework || focus?.stroke
  return (
    <div className="mt-5 pt-4" style={{ borderTop: '1px solid var(--line)' }}>
      <div className="eyebrow" style={{ color: 'var(--blue)' }}>
        {lang === 'zh' ? '当前重点' : 'Current focus'}
      </div>
      {hasFocus ? (
        <div className="mt-2 space-y-3">
          {focus?.framework && (
            <div>
              <div className="body font-semibold leading-tight">
                {frameworkLabel(focus.framework.framework, lang)}
              </div>
              <div className="chip mt-0.5" style={{ color: bandColor(focus.framework.band), fontWeight: 500 }}>
                {lang === 'zh' ? '健康度' : 'health'} {Math.round(focus.framework.health)} · {bandLabel(focus.framework.band, lang)}
              </div>
            </div>
          )}
          {focus?.stroke && (
            <div>
              <div className="body font-semibold leading-tight">
                {dimLabel(focus.stroke.dimension, lang)}
              </div>
              <div className="chip mt-0.5" style={{ color: 'var(--muted)', fontWeight: 500 }}>
                {lang === 'zh' ? '得分' : 'score'} {focus.stroke.score.toFixed(1)} · {lang === 'zh' ? '最弱技术' : 'weakest stroke'}
              </div>
              {focus.stroke.top_patterns.length > 0 && (
                <ul className="mt-1.5 space-y-0.5">
                  {focus.stroke.top_patterns.slice(0, 2).map((p, i) => (
                    <li key={i} className="caption flex gap-1.5">
                      <span style={{ color: 'var(--faint)' }}>•</span>
                      <span>{p.statement}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="body font-semibold mt-1">
            {lang === 'zh' ? '暂无明确重点' : 'No clear focus yet'}
          </div>
          <div className="caption mt-0.5">
            {lang === 'zh'
              ? '当某个薄弱点跨越多个技术时就会出现。继续记录。'
              : 'Appears once a weakness spans multiple strokes. Keep logging.'}
          </div>
        </>
      )}
    </div>
  )
}
```

- [ ] **Step 6: Update `Dashboard` to use language and thread it down**

Replace the `Dashboard` component (lines 217-266) with:

```tsx
export default function Dashboard(
  { scores, focus, frameworks }: { scores: Scores; focus: Focus | null; frameworks: Framework[] },
) {
  const { lang } = useLang()

  return (
    <section className="space-y-3">
      <div className="eyebrow">{lang === 'zh' ? '概览' : 'At a Glance'}</div>
      <div className="grid gap-4 lg:grid-cols-2">
      <div className="card p-6 rise" style={{ animationDelay: '40ms' }}>
        <div className="flex items-start justify-between">
          <div>
            <div className="accent-bar" style={{ background: 'var(--green)' }} />
            <h2 className="heading mt-2">{lang === 'zh' ? '技术得分' : 'Stroke Scores'}</h2>
            <p className="caption mt-0.5">
              {lang === 'zh' ? '六个维度，0–100 评分' : 'six dimensions, scored 0–100'}
            </p>
          </div>
          <Ring value={scores.overall} size={62} label={lang === 'zh' ? '总评' : 'overall'} />
        </div>
        <Radar dims={scores.dimensions} lang={lang} />
      </div>

      <div className="card p-6 flex flex-col rise" style={{ animationDelay: '120ms' }}>
        <div className="flex items-start justify-between">
          <div>
            <div className="accent-bar" style={{ background: 'var(--blue)' }} />
            <h2 className="heading mt-2">{lang === 'zh' ? '框架健康度' : 'Framework Health'}</h2>
            <p className="caption mt-0.5">
              {lang === 'zh' ? '你的力学机制在各种技术中的表现' : 'how your mechanics hold up across every stroke'}
            </p>
          </div>
          <div className="text-right">
            <div className="eyebrow">{lang === 'zh' ? '连续周数' : 'Streak'}</div>
            <div className="mt-1 flex items-baseline gap-1 justify-end">
              <span className="display">{scores.streak}</span>
              <span className="caption">{lang === 'zh' ? '周' : 'wk'}</span>
            </div>
          </div>
        </div>

        <div className="mt-5 space-y-3.5 flex-1">
          {frameworks.length === 0 ? (
            <p className="caption">
              {lang === 'zh'
                ? 'Rally 在发现跨技术模式时会建立这些支柱。继续记录。'
                : 'Rally builds these pillars as it spots patterns across your strokes. Keep logging.'}
            </p>
          ) : (
            frameworks.map((f) => <FrameworkRow key={f.framework} f={f} lang={lang} />)
          )}
        </div>

        <CurrentFocus focus={focus} lang={lang} />
      </div>
      </div>
    </section>
  )
}
```

- [ ] **Step 7: Verify the build**

Run: `cd frontend && npx tsc --noEmit`
Expected: no TypeScript errors

- [ ] **Step 8: Commit**

```bash
git add frontend/src/components/Dashboard.tsx
git commit -m "feat: wire all static Chinese labels into Dashboard"
```

---

### Task 13: Integration verification

**Files:**
- None (verification only)

- [ ] **Step 1: Run all backend tests**

Run: `cd backend && python -m pytest -v -m "not live"`
Expected: all tests PASS

- [ ] **Step 2: Run all backend tests including live translation**

Run: `cd backend && python -m pytest tests/test_translate_api.py::test_live_translate_api -v -m live`
Expected: PASS (confirms real Qwen translation works end-to-end)

- [ ] **Step 3: Verify frontend builds cleanly**

Run: `cd frontend && npx tsc --noEmit && npx vite build`
Expected: no errors, build succeeds

- [ ] **Step 4: Start the app and verify the toggle works**

Run: `cd backend && uvicorn app.main:app --reload`
Open `http://localhost:8000` in a browser and verify:
1. `EN / 中` toggle is visible in the header next to "memory-first coach"
2. Toggling to `中` translates briefing content (if a briefing exists)
3. Toggling to `中` translates pattern statements in Scout Report
4. Toggling to `中` translates observation fields in Journal (for video sessions)
5. Enum labels (dimension names, framework names, tag badges) stay English
6. `raw_note` and `source_ref` stay in original language
7. Refreshing the page keeps the language preference
8. Toggling back to `EN` shows original English content instantly

- [ ] **Step 5: Commit any final fixes**

If any issues were found and fixed during verification:

```bash
git add -A
git commit -m "chore: final integration fixes for bilingual feature"
```

---

## Self-Review

### 1. Spec coverage

| Requirement | Covered by |
|---|---|
| `translations` table with `source_hash`, `target_lang`, `source_text`, `translated_text`, `created_at` | Task 1 |
| `translate_batch(conn, texts, target) -> list[str]` with 5 behaviors | Tasks 3-4 |
| `translate_system.jinja` prompt | Task 2 |
| `POST /api/translate` route | Tasks 5-6 |
| `LangContext` with `localStorage` persistence | Task 7 |
| Header `EN / 中` toggle | Task 9 |
| `useTranslated` hook with module-level cache, dedup, fallback | Task 7 |
| Static Chinese label maps (dimensions, frameworks, concepts, tags, bands) | Task 8 |
| Language-aware `dimLabel`, `frameworkLabel`, `conceptLabel`, `bandLabel`, `tagLabel` | Task 8 |
| `BriefingCard` translates `[content]` + all static labels | Task 9 |
| `ScoutReport` translates all `pattern.statement` in one batch + all static labels | Task 10 |
| `Journal` translates video observation fields in one batch + all static labels | Task 11 |
| `Dashboard` all static labels (radar, frameworks, focus, headings) | Task 12 |
| "Rally" brand name never translated | Tasks 9, 12 (hardcoded as-is) |
| `raw_note` never translated | Tasks 9, 11 (never passed to `useTranslated`) |
| `source_ref` never translated | Task 11 (rendered as-is) |
| Content generation stays English | No changes to generation code |
| Testing: cache-miss, cache-hit, batching, en passthrough, LLM failure, API, live | Tasks 3, 5 |
| Frontend build clean | Task 13 |

### 2. Placeholder scan

No TBDs, TODOs, or "implement later" markers. All code is fully specified.

### 3. Type consistency

- `translate_batch` signature: `(conn: sqlite3.Connection, texts: list[str], target: str) -> list[str]` — consistent across Tasks 3, 4, 5, 6
- `TranslateIn` model: `texts: list[str]`, `target: str` — consistent with `POST /api/translate` contract
- `useTranslated(texts: string[]): string[]` — used consistently in Tasks 9, 10, 11
- `LangContext` value: `{ lang: 'en' \| 'zh', setLang: (l: 'en' \| 'zh') => void }` — consistent across Tasks 7, 9, 10, 11, 12
- `Lang` type exported from `types.ts` — imported by Tasks 8, 10, 11, 12
- All label functions accept `(value, lang?: Lang)` defaulting to `'en'` — backward compatible, used in Tasks 9-12