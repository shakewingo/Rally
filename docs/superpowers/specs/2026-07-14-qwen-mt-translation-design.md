# Qwen-MT Translation Quality Upgrade — Design

**Date:** 2026-07-14
**Status:** Approved
**Related:** `2026-07-09-bilingual-ai-content-design.md` (the bilingual UI this replaces the MT layer of)

## Problem

The bilingual UI's free-form-prose translation layer uses the Alibaba Cloud Machine
Translation SDK (`aliyun-python-sdk-alimt`, `TranslateGeneral`, `general` scene). The Chinese
output has two quality problems:

1. **Tennis terminology is wrong** — terms like *backswing*, *racket head*, *kinetic chain*,
   *open stance* are translated literally instead of using the vocabulary a Chinese tennis
   coach actually uses.
2. **Sentences read unnaturally** — stiff, machine-translated grammar rather than how a coach
   would phrase an observation.

The static-dictionary layer (`ui-zh.ts`, `types.ts` label maps) is unaffected — it is
hand-curated and already correct. Only the dynamic AI-prose path (briefing text, pattern
statements, observations, concept labels) is in scope.

## Approach

Replace the Alibaba MT SDK with **Qwen-MT** (`qwen-mt-plus`), a purpose-built translation
model on the same DashScope platform Rally already uses for extraction/consolidation/briefing.
Qwen-MT produces markedly more natural Chinese than the general MT engine and accepts a
**term-intervention glossary** so tennis vocabulary is forced to the correct equivalents.

Two mechanisms Qwen-MT also offers — `domains` (a domain-style prompt) and `tm_list`
(translation-memory example pairs) — are **deliberately not used**. The model's default output
is already natural, and a static term glossary is the one thing it cannot know on its own.
Keeping the surface minimal matches the project's thin-code discipline.

### Architecture

```
useTranslate() → POST /api/translate → DashScope chat-completions (qwen-mt-plus)
                                          └─ extra_body.translation_options:
                                               source_lang: "auto"
                                               target_lang: "Chinese"
                                               terms: TENNIS_GLOSSARY
```

The endpoint's chunking strategy is unchanged: split the incoming `texts` into ~4000-char
chunks, join each with the `\n\n---\n\n` separator, translate in parallel (max 3 workers),
split the result back, and fall back to per-text translation if the separator split doesn't
round-trip. Only the innermost `_call(text)` changes — from an `AcsClient` +
`TranslateGeneralRequest` round-trip to an OpenAI-compatible `chat.completions.create` call
with `model="qwen-mt-plus"` and `extra_body={"translation_options": {...}}`.

Because Rally already instantiates an OpenAI-compatible client against DashScope in `qwen.py`,
the same client/credentials (`QWENCLOUD_API_KEY`, `QWEN_BASE_URL`) are reused — no new auth.

### Components

**`backend/app/translate.py` (new).** Holds:
- `TENNIS_GLOSSARY: list[dict[str, str]]` — ~50-80 `{"source": <en>, "target": <zh>}` term
  pairs (strokes, mechanics, coaching phrases, framework names). Same spirit as
  `DIM_LABEL_ZH` in `types.ts`: a flat static mapping, easy to extend.
- `translate_texts(texts: list[str]) -> list[str]` — the chunk/parallel/fallback logic moved
  out of `main.py` so the endpoint stays thin. Calls Qwen-MT via the shared OpenAI client.

**`backend/app/main.py`.** The `/api/translate` endpoint shrinks to input validation + a call
to `translate.translate_texts`. The `/api/health/mt` diagnostic is updated to ping Qwen-MT
instead of the Alibaba SDK. **`/api/health` also references the `ALIMT_*` names** in its
`credentials` block (`alimt_id_set`, `alimt_secret_set`, `mt_configured`) — that block must be
updated in the same change, or those names go undefined when `config.py` drops them.

**`backend/app/config.py`.** Add `QWEN_MT_MODEL = _env("QWEN_MT_MODEL", "qwen-mt-plus")`. The
`ALIMT_*` config lines are removed (no longer used) — see the `/api/health` note above for the
one other reference that must be updated in lockstep.

**`backend/pyproject.toml`.** Remove `aliyun-python-sdk-alimt` (verified: only `main.py`
imported it; nothing else uses it). **Keep `aliyun-python-sdk-core`** — `oss2` requires it as a
transitive dependency (`oss2 2.19.1` declares `aliyun-python-sdk-core>=2.13.12`), so the package
must stay installed regardless. The explicit line may be left in place for clarity; do not
remove it on the assumption that OSS vendors its own core (it does not).

**`frontend/src/useTranslate.ts`.** Bump the cache key `rally-zh-v2` → `rally-zh-v3` so
Alibaba-MT translations cached in localStorage are discarded and re-fetched via Qwen-MT. The
legacy-key cleanup line is updated to remove `rally-zh-v2` too.

**`frontend/src/ui-zh.ts`.** The header comment (already corrected to "Alibaba Cloud Machine
Translation path") is updated to "Qwen-MT translation path".

**`frontend/src/types.ts`.** The stale comment at the `DIM_LABEL_ZH` map — "AI prose is
translated separately via the useTranslate() Google path." — is corrected to reference the
Qwen-MT path (it predates even the Alibaba migration).

### Data flow

Unchanged from the current design. The frontend batches untranslated strings into 24-string
chunks, POSTs them, caches real translations (never identity/empty), and re-renders via the
`useSyncExternalStore` version bump. Only the translation engine behind the endpoint changes.

### Error handling

Identical discipline to the current implementation: a Qwen-MT call that fails (after retries)
returns the original English text for that item, so the frontend leaves it uncached and
retries on the next toggle — no data loss, no cache poisoning.

### Glossary content (initial draft)

Drawn from the actual pattern/observation vocabulary in the seeded DB:

| English | Chinese | | English | Chinese |
|---|---|---|---|---|
| forehand | 正手 | | backswing | 引拍 |
| backhand | 反手 | | follow-through | 随挥 |
| serve | 发球 | | contact point | 击球点 |
| volley | 截击 | | racket head | 拍头 |
| slice | 切削 | | weight transfer | 重心转移 |
| topspin | 上旋 | | hip rotation | 转髋 |
| open stance | 开放式站位 | | shoulder turn | 转肩 |
| closed stance | 关闭式站位 | | kinetic chain | 动力链 |
| footwork | 步法 | | trunk stability | 躯干稳定性 |
| split step | 分腿垫步 | | timing | 击球时机 |

(Full list curated in `translate.py`; extend as new terminology appears.)

## Testing

- Unit: `translate_texts` with `qwen.*` faked at the client seam — happy path, chunk split
  round-trip, separator-split mismatch → per-text fallback, call failure → original text.
- The existing fast suite must stay green after the Alibaba SDK removal (no import errors).
- Manual: toggle to Chinese on the seeded demo, confirm tennis terms render correctly and prose
  reads naturally; confirm the `v2→v3` cache bump forces a re-translate.

## Out of scope

- `domains` / `tm_list` Qwen-MT features (deliberately omitted — see Approach).
- The static UI-chrome dictionary (`ui-zh.ts`, `types.ts`) — already correct, untouched.
- Video-ingestion translation quality (separate polish loop).
