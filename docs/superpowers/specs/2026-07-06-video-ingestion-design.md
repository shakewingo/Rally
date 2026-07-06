# Rally — Video Ingestion (design)

**Date:** 2026-07-06 · **Roadmap:** Day 5 · **Status:** approved design, ready for a plan
**Supersedes:** the 2026-07-05 draft (written against the end-of-Day-2 codebase). This version
reconciles the design with the current `d4-dashboard` mainline (briefing + dashboard +
dup-guardrail + componentized frontend) and promotes **OSS upload into scope** for this pass.

## 1. Goal

Add **video clips** as a first-class input alongside text notes, proving Rally's
modality-decoupled seam: a clip is watched by Qwen-VL, extracted into the *same*
`Observation` schema, and flows through the *unchanged* memory core (consolidation, decay,
scores, briefing). Success = **a clip produces stored observations that consolidate into the
same patterns / scores / briefing a text note would** — no new memory machinery.

Out of scope: pose estimation / biomechanics (PLAN §3 cut — qualitative only); any
consolidation/retrieval redesign (the memory core is modality-blind by design); clip-search
via multimodal embeddings (§10 parked).

## 2. Key facts (verified Jul 2026; see memory `dashscope-video-api` + Alibaba docs)

- Qwen-VL video understanding runs through the **same OpenAI-compatible endpoint** Rally
  already uses (`dashscope-intl…/compatible-mode/v1`, `openai` SDK) via
  `chat.completions.create` with a `video_url` content part. **No new SDK for the model call.**
- The clip must be at a **public HTTPS URL** (or presigned). The OpenAI-compatible path cannot
  read a *private* OSS object (that needs the native `dashscope` SDK + a resolve header) — so
  our OSS objects are **public-read** and their stable public URL is what we store + send.
- **Model choice drives the hard duration cap.** `qwen3-vl-plus` supports up to ~1 hr / 2 GB;
  `qwen-vl-max` / older qwen-vl cap around **40 s**. We target ≤ 60 s clips → **default
  `qwen3-vl-plus`** (verify the exact model id live before relying on it). Resolution
  sweet-spot is **480×480–2560×2560** (outside → accuracy degrades, *not* a hard reject).
- `fps` (default 2) controls frame sampling → controls token cost; video is billed as **input
  tokens** (frames × per-frame tokens), no flat per-video fee. Cost ≈ `fps × duration × resolution`.

## 3. Decisions

- **Scope this pass — Phase 1 (URL) *and* OSS upload.** Public clip URL proves the whole
  video→memory loop; the OSS file-upload path is the demoable intake (file picker → OSS →
  same URL path) and strengthens the Alibaba-usage story. Both ship this pass.
- **Extraction — synchronous** (block + "Rally is watching…" spinner). Reuses the existing
  `pending/ingested/failed` + raw-fallback + consolidation flow; `pending` leaves a clean
  async upgrade path if clips get long.
- **Seam — functional siblings** (not an Ingestor class hierarchy — over-engineering for two
  modalities; not a separate endpoint — would duplicate the raw-fallback body). Text and video
  both emit the same JSON-array → same `parse_observations` → same `Observation`s.
- **Format — mp4-only for this pass** (the format the docs confirm); `.mov`/`.webm` are a
  trivial post-verification add.
- **OSS objects public-read**, stable URL stored in `media_ref`. Rationale: the VL path can't
  read private OSS, and a *stable* URL keeps journal `<video>` playback working (a presigned
  URL would expire and break replay). Presigned / native-SDK is the parked "production" path (§10).
- **No ffprobe.** Size/duration/resolution are pre-checked **client-side** via a hidden
  `<video>`'s `loadedmetadata` before upload; the server keeps an exact **size + MIME**
  backstop; the VL API is the final duration enforcer. Avoids an `ffmpeg` system dependency.

## 4. Architecture — modules (reconciled to current code)

The seam is `parse_observations`: text and video both produce the same JSON-array contract →
same parser → same `Observation`s. Everything downstream is untouched. **No schema change** —
`sessions.source` (`text|video`), `media_ref`, `ingest_model` already exist.

| File | Change |
|---|---|
| `app/qwen.py` | + pure `_build_vl_messages(prompt, video_url, *, system, fps)` and `vl_chat(...)` — builds a multimodal message (`video_url` content part) and calls the VL model; returns reply text. Mirrors `chat()`. New model boundary. |
| `app/prompts/video_extraction_system.jinja` (new) | VL extraction system prompt (§7). Prompts are Jinja files loaded via `prompts.render()` — **not** an inline string. |
| `app/ingest.py` | + `VIDEO_EXTRACTION` render + `extract_video(video_url) -> (list[Observation], model)`. **Reuses `parse_observations` verbatim.** |
| `app/video.py` (new) | Video concerns: `VideoConstraintError`, `check_video_url(url)` (pre-flight HEAD), and OSS `upload_clip(data, filename) -> public_url`. Keeps `ingest.py` focused on extraction and `sessions.py` free of HTTP/OSS. |
| `app/sessions.py` | Factor the insert→extract→raw-fallback→status body out of `log_session` into a shared `_finalize(conn, session_id, extract_fn, model_label)`; add `log_video_session(conn, video_url, played_at)`. `log_session` (text) also uses `_finalize`. **Scope `find_duplicates` to `source='text'`** (a video's empty `raw_note` must not collide); add `find_duplicate_media(conn, url)`. |
| `app/main.py` | `SessionIn`: `note: str \| None`, + `video_url: str \| None`, `model_validator` requiring **exactly one** of note/video_url. `create_session` runs the text dup-guard only for notes; the video branch runs `video.check_video_url` pre-flight (→ 422, no row) + optional media-dup 409, then `log_video_session`. + `POST /api/uploads` (multipart → `{video_url}`). |
| `app/config.py` | + `QWEN_VL_MODEL`, `QWEN_VL_FPS`, the video-constraint block (§6), and OSS creds (`OSS_ENDPOINT/BUCKET/ACCESS_KEY_ID/ACCESS_KEY_SECRET`). |
| `pyproject.toml` | + `oss2` dependency (Alibaba OSS SDK). |
| `frontend/src/types.ts` | `Session` gains `source: 'text'\|'video'` + `media_ref: string \| null`. |
| `frontend/src/App.tsx` | Text/Clip toggle in the "Log a session" card: Clip mode = file picker (client pre-check → upload) **+** optional paste-URL field + a limits hint; "Log clip" → same submit → consolidate → briefing → banner flow. |
| `frontend/src/components/Journal.tsx` | For `source==='video'`, render an HTML5 `<video controls>` from `media_ref` in place of the note paragraph; keep the same consolidation diff tags. |
| `.env.example` / `deploy/prep.sh` | Document + ship the new OSS/VL env vars to the ECS `.env` (systemd `EnvironmentFile`). |

## 5. Flow (downstream unchanged)

**Upload path (OSS):**
```
(frontend) pick file → client <video> loadedmetadata pre-check (size/duration/resolution)
  → POST /api/uploads (multipart)
      → server re-check size + MIME (exact, from bytes)  [fail → 422, no OSS spend]
      → video.upload_clip: oss2 put_object(key=clips/<uuid>.mp4, Content-Type=video/mp4, public-read)
      → { video_url: https://<bucket>.oss-<region>.aliyuncs.com/clips/<uuid>.mp4 }
  → POST /api/sessions { video_url }   (same path as the URL flow below)
```

**URL path (public link, and the tail of the upload path):**
```
POST /api/sessions { video_url }
  → video.check_video_url(url)        # pre-flight HEAD; VideoConstraintError → 422 + hint (no row)
  → (optional) find_duplicate_media → 409 unless force
  → log_video_session
      → INSERT session (source='video', media_ref=url, raw_note='', status='pending')
      → _finalize(extract_video):
           qwen.vl_chat(QWEN_VL_MODEL, url, fps=QWEN_VL_FPS) → parse_observations
           success → insert observations; status='ingested'; ingest_model=QWEN_VL_MODEL
           failure → status='failed'; media_ref kept; mapped error; 201 (raw-fallback)
  → (frontend) POST /api/consolidate  → same patterns / scores / diff banner → briefing
```

Failure lanes, parallel to text:
- **Client pre-check** (too big/long, wrong type) → inline UI error, nothing uploaded.
- **Upload re-check** (size/MIME) → `422`, no OSS/VL spend.
- **URL pre-flight** (bad scheme, not a video) → `422` + hint, no session row, no VL call.
- **VL-side failure** (URL unreachable/expired, model rejects clip, unparseable output) →
  raw-fallback `status='failed'` + mapped `error`, `201`, clip link kept.

## 6. Constraints — check what we honestly can, hint the rest

Config block (`qwen3-vl-plus` defaults; **hard** = reject, **soft** = demo guardrail):

```python
# Video constraints — see memory dashscope-video-api. Hard = reject; soft = demo guardrail.
VIDEO_ALLOWED_EXTS = (".mp4",)   # the one format the docs confirm this pass
VIDEO_MAX_MB       = 100         # hard: exact on upload; HEAD Content-Length on URL
VIDEO_MAX_SECONDS  = 60          # within qwen3-vl-plus's range; caps cost/latency
VIDEO_MIN_DIM      = 480         # resolution band Qwen-VL handles well (soft)
VIDEO_MAX_DIM      = 2560        # (soft)
QWEN_VL_MODEL      = "qwen3-vl-plus"
QWEN_VL_FPS        = 2.0         # frames sampled → drives token cost
```

**Enforceability by path** (the honest part):

| Constraint | Upload path | URL path |
|---|---|---|
| scheme https / non-empty | n/a (our OSS URL) | ✅ reject pre-flight |
| is a video (`.mp4` ext / Content-Type `video/*`) | ✅ exact from bytes | ✅ HEAD request |
| size ≤ `VIDEO_MAX_MB` | ✅ exact (`len(bytes)`) + client `file.size` | ✅ HEAD `Content-Length` (absent → warn-allow) |
| duration ≤ `VIDEO_MAX_SECONDS` | ✅ client `<video>.duration` + VL-API backstop | ⚠️ hint + VL-API enforces |
| resolution within `MIN/MAX_DIM` | ⚠️ client `<video>.videoWidth/Height` (soft warn) | ⚠️ hint + VL-API enforces |

`video.check_video_url(url)` (URL path): validate scheme + `.mp4`; one **HEAD** →
`Content-Type` must be `video/*` (fallback to extension), `Content-Length` ≤ `VIDEO_MAX_MB`
when present (absent → warn-allow). Raises `VideoConstraintError(msg)` → endpoint `422
{detail: msg}`. Duration/resolution are UI hints + VL-API-enforced (errors mapped to friendly
messages).

**Frontend hint** next to the intake:
> *Tennis clip · mp4 · ≤ 60s · ≤ 100 MB · 480–2560px · Rally samples ~2 frames/sec*

422s render inline; a `failed` video card shows *"Rally couldn't read this clip — check the
link is public and within limits."*

## 7. The VL extraction prompt

`video_extraction_system.jinja`, adapted from `extraction_system.jinja`: "you're watching a
short tennis clip," same `stroke` enum (passed in like the text prompt), same **JSON-array
contract**, `source_ref` = a **timecode range** (`"00:12–00:18"`), qualitative only (footwork,
contact point, body rotation, shot outcome — never measurements), `[]` if not tennis. Same
output shape → same `parse_observations` → same `Observation`s.

## 8. Testing (TDD; mock only at the `qwen.vl_chat` / HEAD / OSS seams)

`parse_observations` is already covered (Day 1), so video adds:
- `qwen._build_vl_messages(prompt, video_url, fps)` (pure) — asserts the `video_url` content
  part and `fps`.
- `ingest.extract_video` — mock `vl_chat` returning observations JSON → returns `Observation`s.
- `video.check_video_url` (mock HEAD): good https mp4 → ok; non-video Content-Type → raises;
  oversized `Content-Length` → raises; missing headers → warn-allow; non-http / non-`.mp4` → raises.
- `video.upload_clip` (mock `oss2` bucket): asserts key shape, `Content-Type=video/mp4`,
  returns the expected public URL; oversized/bad-MIME rejected before any put.
- `sessions.log_video_session` raw-fallback — VL error → `status='failed'`, `media_ref` kept, `raw_note=''`.
- `sessions.find_duplicates` ignores `source='video'` rows (empty-note collision regression).
- API: `POST /api/sessions {video_url}` faking `vl_chat` → `source='video'`, observations, then
  `/api/consolidate` produces the same patterns/scores; bad `video_url` → `422` + hint, **no row**;
  exactly-one-of note/video_url (→ 422 otherwise); `POST /api/uploads` (fake OSS): valid mp4 →
  `{video_url}`; oversized / wrong-type → `422`, **no OSS call**.
- one opt-in `@pytest.mark.live` on a real public mp4 clip URL.

Run: `cd backend && uv run pytest` (fast, VL/OSS faked) · `uv run pytest -m live -o addopts=""` (+ live).

## 9. Frontend detail

- **Intake toggle** in the "Log a session" card: `Text | Clip`. Text = today's textarea. Clip =
  file picker + optional URL field + the limits hint. On file pick, a hidden `<video>` reads
  `loadedmetadata`; over-limit → inline error, no upload. Submit → (upload if file) →
  `/api/sessions {video_url}` → existing `consolidate` + `briefing` + banner flow (unchanged).
- **Journal card:** `source==='video'` renders `<video controls src={media_ref}>` (with the
  same time/status header and diff tags) instead of the note paragraph. `raw_note` is `''` for
  video, so the paragraph is simply not rendered in that branch.
- `Session` type gains `source` + `media_ref`.

## 10. Parked (documented, not built now)

- **Presigned / private-OSS path** (`X-DashScope-OssResourceResolve` + native `dashscope` SDK)
  — the "production" alternative to public-read; not needed for a single-user demo.
- **ffprobe server-side probe** — exact duration/resolution before the VL call; superseded here
  by the client `loadedmetadata` pre-check (no `ffmpeg` dependency).
- **Clip-search via multimodal embeddings** (`tongyi-embedding-vision-plus/flash`, native
  `dashscope` SDK) — a search feature, not memory consolidation; the same YAGNI we rejected for
  text retrieval.

## 11. Risks / notes

- **Latency:** a synchronous VL call on a 60 s clip at fps 2 is a ~10–40 s request; the spinner
  covers it; `pending` status is the async escape hatch if needed.
- **Token cost:** `fps` and `VIDEO_MAX_SECONDS` are the two dials; keep demo clips short (10–30 s).
- **OSS Content-Type:** must set `video/mp4` on `put_object` or both the HEAD check and browser
  playback break.
- **Public-read exposure / traffic cost:** acceptable for a handful of demo clips; rotate the
  RAM key and lock the bucket down after the hackathon.
- **URL honesty:** the URL path genuinely can't verify duration/resolution from a link — hint +
  VL-API-enforced. The upload path closes that gap client-side.
- **Prompt quality drives extraction quality** (same as text) — the VL prompt + strict
  `parse_observations` + raw-fallback keep a bad reply from losing the session.
