# Video Ingestion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add video clips as a first-class input alongside text notes — a clip is watched by Qwen-VL, extracted into the same `Observation` schema, and flows through the unchanged memory core; clips can be pasted as a public URL or uploaded as a file to Alibaba OSS.

**Architecture:** Functional siblings on the existing seam. `qwen.vl_chat` is a new model boundary; `ingest.extract_video` reuses `parse_observations` verbatim; `sessions._finalize` factors the shared insert→extract→raw-fallback body so text and video share it; a new `video.py` holds URL pre-flight + OSS upload. No schema change (`source`/`media_ref`/`ingest_model` already exist). The frontend gains a Text/Clip toggle and renders `<video>` in the Journal.

**Tech Stack:** Python 3.12 · FastAPI · Pydantic v2 · SQLite · `openai` SDK (Qwen OpenAI-compatible endpoint) · `oss2` (Alibaba OSS) · pytest · React 19 + Vite + TypeScript + Tailwind.

**Spec:** [docs/superpowers/specs/2026-07-06-video-ingestion-design.md](../specs/2026-07-06-video-ingestion-design.md)

**Branch:** `day5-video` (already created off `d4-dashboard`).

**Conventions to follow:**
- TDD: failing test → run (see it fail) → minimal impl → run (see it pass) → commit.
- Backend tests: `cd backend && uv run pytest` (fast, network faked). Live: `uv run pytest -m live -o addopts=""`.
- LLM/HTTP/OSS are faked at their seams (`qwen.vl_chat`, `video._head`, `video._bucket`) — never hit the network in the fast suite.
- Git identity: use the repo's default identity (no `--author` override).
- Frontend has no test runner; its "verify" step is `cd frontend && npm run build` (type-checks) + a manual check.

---

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `backend/app/config.py` | + VL model/fps, video-constraint block, OSS creds | 1, 3, 6 |
| `backend/app/qwen.py` | + `_build_vl_messages` (pure) + `vl_chat` (model boundary) | 1 |
| `backend/prompts/video_extraction_system.jinja` + `video_extraction_user.jinja` | VL extraction prompt | 2 |
| `backend/app/ingest.py` | + `extract_video` (reuses `parse_observations`) | 2 |
| `backend/app/video.py` (new) | `VideoConstraintError`, `check_video_url`, `check_upload`, `upload_clip` | 3, 6 |
| `backend/app/sessions.py` | `_finalize` refactor, `log_video_session`, dup scoping | 4 |
| `backend/app/main.py` | `SessionIn` (exactly-one), video branch in `create_session`, `POST /api/uploads` | 5, 6 |
| `backend/pyproject.toml` | + `oss2` dependency | 6 |
| `frontend/src/types.ts` | `Session` += `source`, `media_ref` | 7 |
| `frontend/src/components/Journal.tsx` | render `<video>` for video sessions | 7 |
| `frontend/src/App.tsx` | Text/Clip toggle, client pre-check, upload flow | 8 |
| `backend/.env.example` · `deploy/prep.sh` | ship OSS/VL env vars to ECS | 9 |
| `PLAN.md` · `README.md` | Day 5 status log + docs | 10 |

---

## Task 1: `qwen.vl_chat` — the VL model boundary

**Files:**
- Modify: `backend/app/config.py`
- Modify: `backend/app/qwen.py`
- Test: `backend/tests/test_qwen_vl.py` (new)

- [ ] **Step 1: Add VL config**

In `backend/app/config.py`, after the `QWEN_EMBEDDING_MODEL` line, add:

```python
# --- Video ingestion (Day 5) ---
QWEN_VL_MODEL = _env("QWEN_VL_MODEL", "qwen3-vl-plus")  # duration cap ~1hr; qwen-vl-max caps ~40s
QWEN_VL_FPS = float(_env("QWEN_VL_FPS", "2.0"))         # frames sampled/sec → drives token cost
```

- [ ] **Step 2: Write the failing test**

Create `backend/tests/test_qwen_vl.py`:

```python
"""Unit tests for the VL message builder — pure, no network."""

from app.qwen import _build_vl_messages


def test_build_vl_messages_has_video_part_and_fps():
    msgs = _build_vl_messages("describe the swing", "https://x/clip.mp4", system="you watch tennis", fps=2.0)
    assert msgs[0] == {"role": "system", "content": "you watch tennis"}
    parts = msgs[1]["content"]
    video = next(p for p in parts if p["type"] == "video_url")
    assert video["video_url"]["url"] == "https://x/clip.mp4"
    assert video["fps"] == 2.0
    assert any(p["type"] == "text" and p["text"] == "describe the swing" for p in parts)


def test_build_vl_messages_without_system_omits_system_role():
    msgs = _build_vl_messages("p", "https://x/clip.mp4", fps=1.0)
    assert all(m["role"] != "system" for m in msgs)
    assert msgs[0]["role"] == "user"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_qwen_vl.py -v`
Expected: FAIL with `ImportError: cannot import name '_build_vl_messages'`.

- [ ] **Step 4: Implement the builder + `vl_chat`**

In `backend/app/qwen.py`, add after `chat(...)`:

```python
def _build_vl_messages(
    prompt: str, video_url: str, *, system: str | None = None, fps: float = 2.0
) -> list[dict]:
    """Build a multimodal message list carrying a whole-video content part."""
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append(
        {
            "role": "user",
            "content": [
                {"type": "video_url", "video_url": {"url": video_url}, "fps": fps},
                {"type": "text", "text": prompt},
            ],
        }
    )
    return messages


def vl_chat(
    prompt: str,
    video_url: str,
    *,
    system: str | None = None,
    model: str | None = None,
    fps: float = 2.0,
) -> str:
    """Single-turn multimodal completion over a video clip; returns the text content."""
    completion = client().chat.completions.create(
        model=model or config.QWEN_VL_MODEL,
        messages=_build_vl_messages(prompt, video_url, system=system, fps=fps),
    )
    return completion.choices[0].message.content
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/test_qwen_vl.py -v`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add backend/app/config.py backend/app/qwen.py backend/tests/test_qwen_vl.py
git commit -m "Day 5: qwen.vl_chat — VL model boundary + pure message builder"
```

---

## Task 2: `ingest.extract_video` — VL extraction reusing the parser

**Files:**
- Create: `backend/prompts/video_extraction_system.jinja`
- Create: `backend/prompts/video_extraction_user.jinja`
- Modify: `backend/app/ingest.py`
- Test: `backend/tests/test_ingest_video.py` (new)

- [ ] **Step 1: Create the VL prompts**

`backend/prompts/video_extraction_system.jinja`:

```
You are a tennis coach's analyst. You are watching a short tennis clip and turning what you see into structured observations.

Return ONLY a JSON array (no prose, no markdown fences). Each element:
  {"stroke": one of {{ strokes }},
    "situation": short context like "under pressure" or "second serve", or null,
    "outcome": what happens in the clip, or null,
    "error_pattern": the recurring mistake the clip shows, or null,
    "confidence": 0.0-1.0, how clearly the clip supports this observation including exact time range,
    "source_ref": the timecode range this came from, like "00:12-00:18"}

Rules:
- Describe only what is visible: footwork, contact point, body rotation, swing path, shot outcome.
  Qualitative only — never estimate speeds, angles, or measurements.
- Only report what you actually see; never invent. Fewer, well-grounded observations beat many speculative ones.
- Use "competition" for match-play/point situations, "general" if nothing fits.
- Empty array [] is the correct answer for a clip with no tennis content.
```

`backend/prompts/video_extraction_user.jinja`:

```
Watch this tennis clip and extract the observations as specified.
```

- [ ] **Step 2: Write the failing test**

Create `backend/tests/test_ingest_video.py`:

```python
"""extract_video: VL reply → Observations (parse_observations reused). qwen.vl_chat faked."""

import json

from app import config, ingest, qwen

FAKE_VL = json.dumps(
    [
        {
            "stroke": "forehand",
            "situation": "open stance rally",
            "outcome": "heavy topspin, lands deep",
            "error_pattern": None,
            "confidence": 0.7,
            "source_ref": "00:03-00:09",
        }
    ]
)


def test_extract_video_returns_observations_and_model(monkeypatch):
    monkeypatch.setattr(qwen, "vl_chat", lambda *a, **kw: FAKE_VL)
    obs, model = ingest.extract_video("https://x/clip.mp4")
    assert model == config.QWEN_VL_MODEL
    assert len(obs) == 1
    assert obs[0].stroke == "forehand"
    assert obs[0].source_ref == "00:03-00:09"


def test_extract_video_passes_url_and_fps(monkeypatch):
    seen = {}

    def capture(prompt, video_url, **kw):
        seen["url"] = video_url
        seen["fps"] = kw.get("fps")
        return "[]"

    monkeypatch.setattr(qwen, "vl_chat", capture)
    ingest.extract_video("https://x/clip.mp4")
    assert seen["url"] == "https://x/clip.mp4"
    assert seen["fps"] == config.QWEN_VL_FPS
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_ingest_video.py -v`
Expected: FAIL with `AttributeError: module 'app.ingest' has no attribute 'extract_video'`.

- [ ] **Step 4: Implement `extract_video`**

In `backend/app/ingest.py`, add after `extract(...)`:

```python
def extract_video(video_url: str) -> tuple[list[Observation], str]:
    """Run Qwen-VL extraction on a clip URL; returns (observations, model_used)."""
    model = config.QWEN_VL_MODEL
    reply = qwen.vl_chat(
        prompts.render("video_extraction_user.jinja"),
        video_url,
        system=prompts.render("video_extraction_system.jinja", strokes=list(STROKES)),
        model=model,
        fps=config.QWEN_VL_FPS,
    )
    return parse_observations(reply), model
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/test_ingest_video.py -v`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add backend/prompts/video_extraction_system.jinja backend/prompts/video_extraction_user.jinja backend/app/ingest.py backend/tests/test_ingest_video.py
git commit -m "Day 5: ingest.extract_video — VL extraction reusing parse_observations"
```

---

## Task 3: `video.check_video_url` — URL pre-flight constraints

**Files:**
- Modify: `backend/app/config.py`
- Create: `backend/app/video.py`
- Test: `backend/tests/test_video.py` (new)

- [ ] **Step 1: Add the constraint block to config**

In `backend/app/config.py`, after the VL config from Task 1, add:

```python
# Video constraints — hard = reject; soft = demo guardrail (VL API enforces the rest).
VIDEO_ALLOWED_EXTS = (".mp4", ".mov", ".m4v", ".webm")  # common containers Qwen-VL accepts
VIDEO_CONTENT_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime",
                       ".m4v": "video/x-m4v", ".webm": "video/webm"}  # for OSS put + playback
VIDEO_MAX_MB = 100              # hard: exact on upload; HEAD Content-Length on URL
VIDEO_MAX_SECONDS = 60          # within qwen3-vl-plus's range; caps cost/latency (client-checked)
VIDEO_MIN_DIM = 480             # resolution sweet-spot floor (soft, client-hinted)
VIDEO_MAX_DIM = 2560            # resolution sweet-spot ceiling (soft, client-hinted)
```

- [ ] **Step 2: Write the failing test**

Create `backend/tests/test_video.py`:

```python
"""video.check_video_url — scheme/ext/HEAD constraint checks. HEAD faked at video._head."""

import pytest

from app import config, video


def _head_ok(**over):
    base = {"content-type": "video/mp4", "content-length": str(5 * 1024 * 1024)}
    base.update(over)
    return lambda url: base


def test_good_https_mp4_passes(monkeypatch):
    monkeypatch.setattr(video, "_head", _head_ok())
    video.check_video_url("https://cdn.example.com/swing.mp4")  # no raise


def test_non_http_scheme_rejected(monkeypatch):
    monkeypatch.setattr(video, "_head", _head_ok())
    with pytest.raises(video.VideoConstraintError):
        video.check_video_url("ftp://cdn.example.com/swing.mp4")


def test_mov_extension_passes(monkeypatch):
    # A .mov clip (case-insensitive, with a presigned query string) is accepted.
    monkeypatch.setattr(video, "_head", _head_ok(**{"content-type": "video/quicktime"}))
    video.check_video_url("https://rally-clips.oss-cn-hangzhou.aliyuncs.com/demo.MOV?Signature=abc")


def test_unsupported_extension_rejected(monkeypatch):
    monkeypatch.setattr(video, "_head", _head_ok())
    with pytest.raises(video.VideoConstraintError):
        video.check_video_url("https://cdn.example.com/swing.avi")


def test_non_video_content_type_rejected(monkeypatch):
    monkeypatch.setattr(video, "_head", _head_ok(**{"content-type": "text/html"}))
    with pytest.raises(video.VideoConstraintError):
        video.check_video_url("https://cdn.example.com/swing.mp4")


def test_oversize_content_length_rejected(monkeypatch):
    big = str((config.VIDEO_MAX_MB + 1) * 1024 * 1024)
    monkeypatch.setattr(video, "_head", _head_ok(**{"content-length": big}))
    with pytest.raises(video.VideoConstraintError):
        video.check_video_url("https://cdn.example.com/swing.mp4")


def test_missing_headers_warn_allow(monkeypatch):
    monkeypatch.setattr(video, "_head", lambda url: {})  # no content-type/length
    video.check_video_url("https://cdn.example.com/swing.mp4")  # no raise


def test_head_failure_warn_allows(monkeypatch):
    # Presigned OSS URLs are signed for GET → HEAD 403s. A HEAD failure must NOT
    # reject the clip (the VL call + raw-fallback is the real safety net).
    def boom(url):
        raise OSError("403 SignatureDoesNotMatch")

    monkeypatch.setattr(video, "_head", boom)
    video.check_video_url("https://cdn.example.com/swing.mp4?Signature=abc")  # no raise
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_video.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.video'`.

- [ ] **Step 4: Implement `video.py` (URL side only)**

Create `backend/app/video.py`:

```python
"""Video-specific concerns: URL pre-flight constraint checks and OSS upload.

Keeps ingest.py focused on extraction and sessions.py free of HTTP/OSS. The VL
model call itself lives in qwen.vl_chat; this module never imports the model.
"""

import urllib.request
from pathlib import PurePosixPath
from urllib.parse import urlparse

from . import config


class VideoConstraintError(Exception):
    """A clip URL/file fails a hard pre-flight constraint (bad scheme, wrong type, too big)."""


def _head(url: str) -> dict[str, str]:
    """Response headers for a HEAD request, keys lowercased. Mocked in tests."""
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 (scheme checked by caller)
        return {k.lower(): v for k, v in resp.headers.items()}


def check_video_url(url: str) -> None:
    """Pre-flight a clip URL. Raise VideoConstraintError on a hard failure.

    Hard-checks the cheap local things: scheme (http/https) and a supported
    extension (VIDEO_ALLOWED_EXTS; the query string of a presigned URL is
    ignored). Then best-effort a single HEAD to catch an obvious non-video or
    oversize object — but a HEAD *failure* is warn-allowed, because presigned
    OSS URLs are signed for GET and reject HEAD (403). Duration/resolution can't
    be read from a link; the VL API enforces those, and raw-fallback catches a
    bad clip. So the HEAD is a courtesy, never the gatekeeper.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise VideoConstraintError("Clip URL must be a public http(s) link.")
    if PurePosixPath(parsed.path).suffix.lower() not in config.VIDEO_ALLOWED_EXTS:
        raise VideoConstraintError(
            f"Clip must be one of {', '.join(config.VIDEO_ALLOWED_EXTS)}."
        )
    try:
        headers = _head(url)
    except Exception:
        return  # HEAD unsupported/blocked (e.g. GET-presigned URL) → let the VL call decide
    ctype = headers.get("content-type", "")
    if ctype and not ctype.startswith("video/"):
        raise VideoConstraintError(f"URL is not a video (Content-Type: {ctype}).")
    clen = headers.get("content-length")
    if clen and int(clen) > config.VIDEO_MAX_MB * 1024 * 1024:
        raise VideoConstraintError(f"Clip is larger than {config.VIDEO_MAX_MB} MB.")
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/test_video.py -v`
Expected: PASS (8 tests).

- [ ] **Step 6: Commit**

```bash
git add backend/app/config.py backend/app/video.py backend/tests/test_video.py
git commit -m "Day 5: video.check_video_url — URL pre-flight constraint checks"
```

---

## Task 4: `sessions` — `_finalize` refactor + `log_video_session` + dup scoping

**Files:**
- Modify: `backend/app/sessions.py`
- Test: `backend/tests/test_sessions_video.py` (new)

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_sessions_video.py`:

```python
"""log_video_session + dup scoping. extract_video faked; real SQLite."""

import json

import pytest

from app import db, ingest, sessions

FAKE_VL = json.dumps([{"stroke": "serve", "outcome": "flat, wide", "confidence": 0.8, "source_ref": "00:01-00:04"}])
URL = "https://cdn.example.com/swing.mp4"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.init_db()
    c = db.connect()
    yield c
    c.close()


def test_log_video_session_ingests(conn, monkeypatch):
    monkeypatch.setattr(ingest, "extract_video", lambda url: (ingest.parse_observations(FAKE_VL), "qwen3-vl-plus"))
    sid = sessions.log_video_session(conn, URL, "2026-07-06")
    row = sessions.get_session(conn, sid)
    assert row["source"] == "video"
    assert row["media_ref"] == URL
    assert row["raw_note"] == ""
    assert row["status"] == "ingested"
    assert row["ingest_model"] == "qwen3-vl-plus"
    assert len(row["observations"]) == 1
    assert row["observations"][0]["stroke"] == "serve"


def test_log_video_session_raw_fallback_on_failure(conn, monkeypatch):
    def boom(url):
        raise RuntimeError("VL unreachable")

    monkeypatch.setattr(ingest, "extract_video", boom)
    sid = sessions.log_video_session(conn, URL, None)
    row = sessions.get_session(conn, sid)
    assert row["status"] == "failed"
    assert row["media_ref"] == URL  # clip link kept for retry
    assert row["observations"] == []
    assert "VL unreachable" in row["error"]


def test_find_duplicates_ignores_video_rows(conn, monkeypatch):
    # Two video sessions both have raw_note='' — they must NOT be flagged as text duplicates.
    monkeypatch.setattr(ingest, "extract_video", lambda url: ([], "qwen3-vl-plus"))
    sessions.log_video_session(conn, URL, None)
    sessions.log_video_session(conn, "https://cdn.example.com/other.mp4", None)
    assert sessions.find_duplicates(conn, "") == []


def test_find_duplicate_media_matches_same_url(conn, monkeypatch):
    monkeypatch.setattr(ingest, "extract_video", lambda url: ([], "qwen3-vl-plus"))
    sessions.log_video_session(conn, URL, "2026-07-06")
    dups = sessions.find_duplicate_media(conn, URL)
    assert len(dups) == 1
    assert dups[0]["played_at"] == "2026-07-06"
    assert sessions.find_duplicate_media(conn, "https://cdn.example.com/nope.mp4") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_sessions_video.py -v`
Expected: FAIL with `AttributeError: module 'app.sessions' has no attribute 'log_video_session'`.

- [ ] **Step 3: Refactor `log_session` and add the video path**

In `backend/app/sessions.py`, replace the current `log_session` function (the whole `def log_session(...) -> int:` body) with:

```python
def _finalize(conn: sqlite3.Connection, session_id: int, extract_fn) -> None:
    """Run an extractor, store observations, set status; raw-fallback on failure.

    extract_fn() returns (observations, model). Any exception → status='failed',
    error kept, session row preserved (append-only truth — never lose the input).
    """
    try:
        observations, model = extract_fn()
    except Exception as e:
        conn.execute(
            "UPDATE sessions SET status='failed', error=? WHERE id=?", (str(e), session_id)
        )
        return
    _insert_observations(conn, session_id, observations)
    conn.execute(
        "UPDATE sessions SET status='ingested', ingest_model=?, error=NULL WHERE id=?",
        (model, session_id),
    )


def log_session(conn: sqlite3.Connection, note: str, played_at: str | None) -> int:
    """Store a text note, extract, store observations; returns session id."""
    cur = conn.execute(
        "INSERT INTO sessions (played_at, source, raw_note) VALUES (?, 'text', ?)",
        (played_at, note),
    )
    session_id = cur.lastrowid
    _finalize(conn, session_id, lambda: ingest.extract(note))
    return session_id


def log_video_session(conn: sqlite3.Connection, video_url: str, played_at: str | None) -> int:
    """Store a clip reference, extract via Qwen-VL, store observations; returns session id.

    raw_note is '' (the schema requires NOT NULL and a clip has no note); media_ref
    holds the public clip URL, kept even when extraction fails (raw-fallback).
    """
    cur = conn.execute(
        "INSERT INTO sessions (played_at, source, raw_note, media_ref) VALUES (?, 'video', '', ?)",
        (played_at, video_url),
    )
    session_id = cur.lastrowid
    _finalize(conn, session_id, lambda: ingest.extract_video(video_url))
    return session_id
```

- [ ] **Step 4: Scope `find_duplicates` to text + add `find_duplicate_media`**

In `backend/app/sessions.py`, in `find_duplicates`, change the SELECT to only text rows:

```python
    return [
        {"id": r["id"], "played_at": r["played_at"], "created_at": r["created_at"]}
        for r in conn.execute(
            "SELECT id, played_at, created_at, raw_note FROM sessions WHERE source='text'"
        )
        if _normalize(r["raw_note"]) == target
    ]
```

Then add, right after `find_duplicates`:

```python
def find_duplicate_media(conn: sqlite3.Connection, url: str) -> list[dict]:
    """Existing video sessions whose media_ref exactly matches url (accidental re-log guard)."""
    return [
        {"id": r["id"], "played_at": r["played_at"], "created_at": r["created_at"]}
        for r in conn.execute(
            "SELECT id, played_at, created_at FROM sessions WHERE source='video' AND media_ref=?",
            (url,),
        )
    ]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_sessions_video.py tests/test_sessions_api.py -v`
Expected: PASS (new video tests + the existing text/dup/streak tests still green — the refactor is behavior-preserving).

- [ ] **Step 6: Commit**

```bash
git add backend/app/sessions.py backend/tests/test_sessions_video.py
git commit -m "Day 5: sessions._finalize refactor + log_video_session + dup scoping"
```

---

## Task 5: API — exactly-one-source `SessionIn` + video branch in `create_session`

**Files:**
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_sessions_video_api.py` (new)

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_sessions_video_api.py`:

```python
"""API tests for the video session path. qwen.vl_chat + video._head faked; DB real."""

import json

import pytest

from app import qwen, video

FAKE_VL = json.dumps(
    [{"stroke": "backhand", "situation": "stretched wide", "outcome": "sliced short",
      "error_pattern": "slice sits up under pressure", "confidence": 0.75, "source_ref": "00:05-00:11"}]
)
URL = "https://cdn.example.com/swing.mp4"


@pytest.fixture
def fake_vl_ok(monkeypatch):
    monkeypatch.setattr(qwen, "vl_chat", lambda *a, **kw: FAKE_VL)
    monkeypatch.setattr(video, "_head", lambda url: {"content-type": "video/mp4", "content-length": "1048576"})


def test_post_video_session_extracts_and_stores(client, fake_vl_ok):
    resp = client.post("/api/sessions", json={"video_url": URL, "played_at": "2026-07-06"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["source"] == "video"
    assert body["media_ref"] == URL
    assert body["status"] == "ingested"
    assert len(body["observations"]) == 1
    assert body["observations"][0]["stroke"] == "backhand"


def test_video_session_consolidates_like_text(client, fake_vl_ok):
    client.post("/api/sessions", json={"video_url": URL})
    diff = client.post("/api/consolidate").json()["diff"]
    assert isinstance(diff, dict)  # same memory loop — observations became memory ops
    patterns = client.get("/api/patterns").json()
    assert isinstance(patterns, list)


def test_bad_video_url_returns_422_and_stores_nothing(client, monkeypatch):
    monkeypatch.setattr(video, "_head", lambda url: {"content-type": "text/html"})
    resp = client.post("/api/sessions", json={"video_url": URL})
    assert resp.status_code == 422
    assert "not a video" in resp.json()["detail"].lower()
    assert client.get("/api/sessions").json() == []  # no row created


def test_requires_exactly_one_of_note_or_video_url(client):
    assert client.post("/api/sessions", json={}).status_code == 422
    assert client.post("/api/sessions", json={"note": "x", "video_url": URL}).status_code == 422


def test_duplicate_clip_returns_409(client, fake_vl_ok):
    client.post("/api/sessions", json={"video_url": URL})
    resp = client.post("/api/sessions", json={"video_url": URL})
    assert resp.status_code == 409
    assert len(client.get("/api/sessions").json()) == 1
    forced = client.post("/api/sessions", json={"video_url": URL, "force": True})
    assert forced.status_code == 201
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_sessions_video_api.py -v`
Expected: FAIL — posting `{"video_url": ...}` currently 422s on the required `note` field / the video branch doesn't exist.

- [ ] **Step 3: Update imports + `SessionIn` + `create_session`**

In `backend/app/main.py`, update the pydantic import and add `video`/`sessions` (already imported) to the imports:

```python
from pydantic import BaseModel, field_validator, model_validator
```

```python
from . import briefing, config, consolidate, db, memory, qwen, sessions, video
```

Replace the `SessionIn` class with:

```python
class SessionIn(BaseModel):
    note: str | None = None
    video_url: str | None = None
    played_at: str | None = None
    force: bool = False  # set true to log despite an exact-duplicate warning

    @field_validator("note")
    @classmethod
    def note_not_blank(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("note must not be empty")
        return v

    @model_validator(mode="after")
    def exactly_one_source(self):
        if bool(self.note) == bool(self.video_url):
            raise ValueError("provide exactly one of note or video_url")
        return self
```

Replace the `create_session` function body with:

```python
@app.post("/api/sessions", status_code=201)
def create_session(body: SessionIn, conn: sqlite3.Connection = Depends(db.get_db)):
    """Log a session (text note or video clip). Extraction failure still stores the row (201).

    Text: an exact-duplicate note (whitespace-normalized) → 409 unless `force`.
    Video: a bad clip URL → 422 (no row, no VL call); a re-logged clip URL → 409 unless `force`.
    """
    if body.video_url is not None:
        try:
            video.check_video_url(body.video_url)
        except video.VideoConstraintError as e:
            raise HTTPException(status_code=422, detail=str(e))
        if not body.force:
            dups = sessions.find_duplicate_media(conn, body.video_url)
            if dups:
                raise HTTPException(
                    status_code=409,
                    detail={"message": "You already logged this clip.", "duplicates": dups},
                )
        session_id = sessions.log_video_session(conn, body.video_url, body.played_at)
        return sessions.get_session(conn, session_id)

    if not body.force:
        duplicates = sessions.find_duplicates(conn, body.note)
        if duplicates:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "This looks identical to a session you already logged.",
                    "duplicates": duplicates,
                },
            )
    session_id = sessions.log_session(conn, body.note, body.played_at)
    return sessions.get_session(conn, session_id)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_sessions_video_api.py tests/test_sessions_api.py -v`
Expected: PASS — new video-API tests green; existing text-API tests (note required→now optional but text still works, dup, force) still green.

- [ ] **Step 5: Commit**

```bash
git add backend/app/main.py backend/tests/test_sessions_video_api.py
git commit -m "Day 5: /api/sessions video branch — exactly-one-source, 422 pre-flight, clip dup 409"
```

---

## Task 6: OSS upload — `video.upload_clip` + `POST /api/uploads`

**Files:**
- Modify: `backend/pyproject.toml` (+ `oss2`)
- Modify: `backend/app/config.py` (OSS creds)
- Modify: `backend/app/video.py` (`check_upload`, `_bucket`, `upload_clip`)
- Modify: `backend/app/main.py` (`POST /api/uploads`)
- Test: `backend/tests/test_uploads_api.py` (new) + additions to `tests/test_video.py`

- [ ] **Step 1: Add the `oss2` dependency**

Run:

```bash
cd backend && uv add oss2
```

Expected: `pyproject.toml` gains `oss2` under `dependencies`; `uv.lock` updates; install succeeds.

- [ ] **Step 2: Add OSS creds to config**

In `backend/app/config.py`, after the video-constraint block, add:

```python
# --- Alibaba OSS (video clips) — lazy so text-only runs without them ---
OSS_ENDPOINT = os.getenv("OSS_ENDPOINT")
OSS_BUCKET = os.getenv("OSS_BUCKET")
OSS_ACCESS_KEY_ID = os.getenv("OSS_ACCESS_KEY_ID")
OSS_ACCESS_KEY_SECRET = os.getenv("OSS_ACCESS_KEY_SECRET")
```

- [ ] **Step 3: Write the failing tests**

Add to `backend/tests/test_video.py`:

```python
def test_check_upload_rejects_unsupported_ext():
    with pytest.raises(video.VideoConstraintError):
        video.check_upload(b"data", "swing.avi")


def test_check_upload_rejects_oversize():
    big = b"0" * ((config.VIDEO_MAX_MB + 1) * 1024 * 1024)
    with pytest.raises(video.VideoConstraintError):
        video.check_upload(big, "swing.mp4")


class _FakeBucket:
    def __init__(self):
        self.puts = {}

    def put_object(self, key, data, headers=None):
        self.puts["key"] = key
        self.puts["headers"] = headers


def test_upload_clip_puts_public_mp4_and_returns_url(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(config, "OSS_ENDPOINT", "https://oss-cn-hangzhou.aliyuncs.com")
    monkeypatch.setattr(config, "OSS_BUCKET", "rally-clips")
    monkeypatch.setattr(video, "_bucket", lambda: bucket)

    url = video.upload_clip(b"\x00\x01mp4bytes", "swing.mp4")
    assert bucket.puts["key"].startswith("clips/") and bucket.puts["key"].endswith(".mp4")
    assert bucket.puts["headers"]["Content-Type"] == "video/mp4"
    assert bucket.puts["headers"]["x-oss-object-acl"] == "public-read"
    assert url == f"https://rally-clips.oss-cn-hangzhou.aliyuncs.com/{bucket.puts['key']}"


def test_upload_clip_preserves_mov_container(monkeypatch):
    # A .mov upload keeps its extension + gets the right Content-Type (not forced to mp4).
    bucket = _FakeBucket()
    monkeypatch.setattr(config, "OSS_ENDPOINT", "https://oss-cn-hangzhou.aliyuncs.com")
    monkeypatch.setattr(config, "OSS_BUCKET", "rally-clips")
    monkeypatch.setattr(video, "_bucket", lambda: bucket)

    url = video.upload_clip(b"movbytes", "tennis_demo.MOV")
    assert bucket.puts["key"].endswith(".mov")
    assert bucket.puts["headers"]["Content-Type"] == "video/quicktime"
    assert url.endswith(bucket.puts["key"])


def test_upload_clip_rejects_bad_type_before_oss(monkeypatch):
    def fail():
        raise AssertionError("must not build a bucket for an invalid file")

    monkeypatch.setattr(video, "_bucket", fail)
    with pytest.raises(video.VideoConstraintError):
        video.upload_clip(b"data", "swing.avi")
```

Create `backend/tests/test_uploads_api.py`:

```python
"""POST /api/uploads — multipart clip → OSS → {video_url}. OSS put faked at video._bucket."""

from app import config, video


def _fake_oss(monkeypatch):
    class FakeBucket:
        def put_object(self, key, data, headers=None):
            pass

    monkeypatch.setattr(config, "OSS_ENDPOINT", "https://oss-ap-southeast-1.aliyuncs.com")
    monkeypatch.setattr(config, "OSS_BUCKET", "rally-clips")
    monkeypatch.setattr(video, "_bucket", lambda: FakeBucket())


def test_upload_returns_video_url(client, monkeypatch):
    _fake_oss(monkeypatch)
    resp = client.post("/api/uploads", files={"file": ("swing.mp4", b"mp4bytes", "video/mp4")})
    assert resp.status_code == 201
    url = resp.json()["video_url"]
    assert url.startswith("https://rally-clips.oss-ap-southeast-1.aliyuncs.com/clips/")
    assert url.endswith(".mp4")


def test_upload_rejects_wrong_type_without_oss(client, monkeypatch):
    def fail():
        raise AssertionError("must not build a bucket for an invalid file")

    monkeypatch.setattr(video, "_bucket", fail)
    resp = client.post("/api/uploads", files={"file": ("swing.mov", b"data", "video/quicktime")})
    assert resp.status_code == 422
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_video.py tests/test_uploads_api.py -v`
Expected: FAIL — `video.check_upload` / `video.upload_clip` / `_bucket` don't exist; `/api/uploads` 404s.

- [ ] **Step 5: Implement upload in `video.py`**

In `backend/app/video.py`, add `import uuid` at the top (next to the other stdlib imports), then append:

```python
def check_upload(data: bytes, filename: str) -> None:
    """Validate uploaded bytes before spending an OSS put. Raise VideoConstraintError."""
    if PurePosixPath(filename).suffix.lower() not in config.VIDEO_ALLOWED_EXTS:
        raise VideoConstraintError(f"Clip must be one of {', '.join(config.VIDEO_ALLOWED_EXTS)}.")
    if len(data) > config.VIDEO_MAX_MB * 1024 * 1024:
        raise VideoConstraintError(f"Clip is larger than {config.VIDEO_MAX_MB} MB.")


def _bucket():
    """Build an oss2 Bucket from config. Raise RuntimeError if OSS isn't configured. Mocked in tests."""
    import oss2

    if not all(
        (config.OSS_ENDPOINT, config.OSS_BUCKET, config.OSS_ACCESS_KEY_ID, config.OSS_ACCESS_KEY_SECRET)
    ):
        raise RuntimeError("OSS is not configured (set OSS_ENDPOINT/BUCKET/ACCESS_KEY_ID/ACCESS_KEY_SECRET).")
    auth = oss2.Auth(config.OSS_ACCESS_KEY_ID, config.OSS_ACCESS_KEY_SECRET)
    return oss2.Bucket(auth, config.OSS_ENDPOINT, config.OSS_BUCKET)


def upload_clip(data: bytes, filename: str) -> str:
    """Put the clip to OSS (public-read) and return its stable public URL.

    The original container is preserved (a .mov stays a .mov) so both browser
    playback and the VL fetch get the right Content-Type.
    """
    check_upload(data, filename)
    ext = PurePosixPath(filename).suffix.lower()
    key = f"clips/{uuid.uuid4().hex}{ext}"
    content_type = config.VIDEO_CONTENT_TYPES.get(ext, "application/octet-stream")
    _bucket().put_object(
        key, data, headers={"Content-Type": content_type, "x-oss-object-acl": "public-read"}
    )
    host = config.OSS_ENDPOINT.split("://", 1)[-1]  # strip scheme
    return f"https://{config.OSS_BUCKET}.{host}/{key}"
```

- [ ] **Step 6: Add the `/api/uploads` endpoint**

In `backend/app/main.py`, add `File, UploadFile` to the fastapi import:

```python
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
```

Add the endpoint after `create_session` (before `@app.get("/api/sessions")`):

```python
@app.post("/api/uploads", status_code=201)
async def upload_clip(file: UploadFile = File(...)):
    """Upload an mp4 clip to OSS; returns {video_url} to POST to /api/sessions."""
    data = await file.read()
    try:
        url = video.upload_clip(data, file.filename or "clip.mp4")
    except video.VideoConstraintError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"video_url": url}
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_video.py tests/test_uploads_api.py -v`
Expected: PASS (upload unit + API tests). `python-multipart` is required for `UploadFile`; if the test errors with "Form data requires python-multipart", run `uv add python-multipart` and re-run.

- [ ] **Step 8: Full backend suite green**

Run: `cd backend && uv run pytest`
Expected: PASS — all prior tests plus the new video/upload tests.

- [ ] **Step 9: Commit**

```bash
git add backend/pyproject.toml backend/uv.lock backend/app/config.py backend/app/video.py backend/app/main.py backend/tests/test_video.py backend/tests/test_uploads_api.py
git commit -m "Day 5: OSS upload — video.upload_clip + POST /api/uploads (public-read mp4)"
```

---

## Task 7: Frontend types + Journal video rendering

**Files:**
- Modify: `frontend/src/types.ts`
- Modify: `frontend/src/components/Journal.tsx`

- [ ] **Step 1: Extend the `Session` type**

In `frontend/src/types.ts`, add two fields to the `Session` interface (after `raw_note`):

```typescript
export interface Session {
  id: number
  created_at: string
  played_at: string | null
  source: 'text' | 'video'
  raw_note: string
  media_ref: string | null
  status: 'pending' | 'ingested' | 'failed'
  error: string | null
  observations: Observation[]
  consolidation: Consolidation | null
}
```

- [ ] **Step 2: Render `<video>` for video sessions in the Journal**

In `frontend/src/components/Journal.tsx`, in `JournalEntry`, replace the note paragraph:

```tsx
      <p className="text-[13px] leading-relaxed mt-1 whitespace-pre-wrap" style={{ color: '#5c554b' }}>
        {s.raw_note}
      </p>
```

with a branch on `source`:

```tsx
      {s.source === 'video' && s.media_ref ? (
        <video
          controls
          src={s.media_ref}
          className="mt-1.5 w-full rounded-lg"
          style={{ maxHeight: 240, background: '#000' }}
        />
      ) : (
        <p className="text-[13px] leading-relaxed mt-1 whitespace-pre-wrap" style={{ color: '#5c554b' }}>
          {s.raw_note}
        </p>
      )}
```

- [ ] **Step 3: Verify the build type-checks**

Run: `cd frontend && npm run build`
Expected: build succeeds (no TS errors). Ignores at runtime: a `text` session with no `media_ref` renders the note as before.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/types.ts frontend/src/components/Journal.tsx
git commit -m "Day 5: Journal renders <video> for video sessions; Session type += source/media_ref"
```

---

## Task 8: Frontend intake — Text/Clip toggle + upload flow

**Files:**
- Modify: `frontend/src/App.tsx`

- [ ] **Step 1: Add clip state + a client-side metadata pre-check helper**

In `frontend/src/App.tsx`, inside `App()`, add state next to the existing `note`/`playedAt` state:

```tsx
  const [mode, setMode] = useState<'text' | 'clip'>('text')
  const [clipUrl, setClipUrl] = useState('')
  const [clipFile, setClipFile] = useState<File | null>(null)
  const [clipError, setClipError] = useState<string | null>(null)
```

Add this module-level helper above `export default function App()` (mirrors the backend limits so a bad clip is rejected before any upload/VL spend):

```tsx
const MAX_MB = 100
const MAX_SECONDS = 60
const ALLOWED_EXTS = ['.mp4', '.mov', '.m4v', '.webm']

// Read duration/resolution from the file locally; reject over-limit clips before upload.
function precheckClip(file: File): Promise<string | null> {
  return new Promise((resolve) => {
    const name = file.name.toLowerCase()
    if (!ALLOWED_EXTS.some((e) => name.endsWith(e))) {
      return resolve(`Clip must be one of ${ALLOWED_EXTS.join(', ')}.`)
    }
    if (file.size > MAX_MB * 1024 * 1024) return resolve(`Clip is larger than ${MAX_MB} MB.`)
    const el = document.createElement('video')
    el.preload = 'metadata'
    el.onloadedmetadata = () => {
      URL.revokeObjectURL(el.src)
      if (el.duration > MAX_SECONDS) return resolve(`Clip is longer than ${MAX_SECONDS}s.`)
      resolve(null)
    }
    el.onerror = () => resolve('Could not read this video file.')
    el.src = URL.createObjectURL(file)
  })
}
```

- [ ] **Step 2: Add the clip submit handler**

In `App()`, add after `logSession`:

```tsx
  async function logClip() {
    let videoUrl = clipUrl.trim()
    if (clipFile) {
      const form = new FormData()
      form.append('file', clipFile)
      const up = await fetch('/api/uploads', { method: 'POST', body: form })
      if (!up.ok) throw new Error((await up.json()).detail ?? `upload failed (HTTP ${up.status})`)
      videoUrl = (await up.json()).video_url
    }
    const resp = await fetch('/api/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_url: videoUrl, played_at: playedAt || null }),
    })
    if (!resp.ok) throw new Error((await resp.json()).detail ?? `HTTP ${resp.status}`)
    setClipUrl('')
    setClipFile(null)
    const cons = await fetch('/api/consolidate', { method: 'POST' })
    if (cons.ok) setBanner(formatDiff((await cons.json()).diff))
    const brief = await fetch('/api/briefing', { method: 'POST' })
    if (brief.ok) setBriefing(await brief.json())
    await Promise.all([loadScores(), loadPatterns(), loadSessions()])
  }
```

Add a `runClip` wrapper next to `runLog`:

```tsx
  async function runClip() {
    setSubmitting(true)
    setError(null)
    try {
      await logClip()
    } catch (e) {
      setError(String(e))
    } finally {
      setSubmitting(false)
    }
  }
```

- [ ] **Step 3: Add the Text/Clip toggle + clip inputs to the "Log a session" card**

In `App.tsx`, replace the `<form onSubmit={submit} ...>` element (the whole form inside the "Log a session" section) so the mode toggle switches between the existing textarea and a clip intake. The text branch keeps today's textarea + submit; the clip branch adds a file picker + URL field + hint:

```tsx
          <div className="flex items-center gap-1 mb-3">
            {(['text', 'clip'] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => { setMode(m); setError(null) }}
                className="mono text-[11px] px-3 py-1 rounded-full"
                style={mode === m
                  ? { background: 'var(--ink)', color: '#fff' }
                  : { border: '1px solid var(--line)', color: 'var(--muted)' }}
              >
                {m === 'text' ? 'Text note' : 'Video clip'}
              </button>
            ))}
          </div>

          {mode === 'text' ? (
            <form onSubmit={submit} className="space-y-3">
              <div className="flex items-baseline justify-between">
                <label className="eyebrow">Log a session</label>
                {banner && <span className="mono text-[11px]" style={{ color: 'var(--green)' }}>{banner}</span>}
              </div>
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                rows={3}
                placeholder="Played 2h with Alex. Backhand slice kept sailing long whenever he pushed me deep. Serve felt great — maybe 6 aces."
                className="w-full rounded-xl p-3.5 text-[14px] leading-relaxed focus:outline-none focus:ring-2"
                style={{ border: '1px solid var(--line)', background: '#fffdf8' }}
              />
              <div className="flex items-center justify-between gap-3">
                <input
                  type="date"
                  value={playedAt}
                  onChange={(e) => setPlayedAt(e.target.value)}
                  className="mono rounded-lg px-3 py-2 text-[13px]"
                  style={{ border: '1px solid var(--line)', background: '#fffdf8', color: 'var(--muted)' }}
                />
                <button
                  type="submit"
                  disabled={!note.trim() || submitting}
                  className="rounded-lg px-5 py-2.5 text-[13px] font-semibold text-white transition-opacity disabled:opacity-40"
                  style={{ background: 'var(--ink)' }}
                >
                  {submitting ? 'Rally is reading…' : 'Log session'}
                </button>
              </div>
              {error && <p className="mono text-[12px]" style={{ color: 'var(--clay)' }}>{error}</p>}
            </form>
          ) : (
            <div className="space-y-3">
              <div className="flex items-baseline justify-between">
                <label className="eyebrow">Log a clip</label>
                {banner && <span className="mono text-[11px]" style={{ color: 'var(--green)' }}>{banner}</span>}
              </div>
              <input
                type="file"
                accept="video/*"
                onChange={async (e) => {
                  const f = e.target.files?.[0] ?? null
                  setClipError(null)
                  if (f) {
                    const err = await precheckClip(f)
                    if (err) { setClipError(err); setClipFile(null); return }
                  }
                  setClipFile(f)
                }}
                className="mono text-[12px]"
              />
              <div className="mono text-[11px]" style={{ color: 'var(--faint)' }}>
                Tennis clip · mp4/mov · ≤ 60s · ≤ 100 MB · 480–2560px · Rally samples ~2 frames/sec
              </div>
              <input
                type="url"
                value={clipUrl}
                onChange={(e) => setClipUrl(e.target.value)}
                placeholder="…or paste a public https://…/clip.mp4 URL"
                className="w-full rounded-lg px-3 py-2 text-[13px]"
                style={{ border: '1px solid var(--line)', background: '#fffdf8' }}
                disabled={!!clipFile}
              />
              <div className="flex items-center justify-between gap-3">
                <input
                  type="date"
                  value={playedAt}
                  onChange={(e) => setPlayedAt(e.target.value)}
                  className="mono rounded-lg px-3 py-2 text-[13px]"
                  style={{ border: '1px solid var(--line)', background: '#fffdf8', color: 'var(--muted)' }}
                />
                <button
                  type="button"
                  onClick={runClip}
                  disabled={submitting || (!clipFile && !clipUrl.trim())}
                  className="rounded-lg px-5 py-2.5 text-[13px] font-semibold text-white transition-opacity disabled:opacity-40"
                  style={{ background: 'var(--ink)' }}
                >
                  {submitting ? 'Rally is watching…' : 'Log clip'}
                </button>
              </div>
              {clipError && <p className="mono text-[12px]" style={{ color: 'var(--clay)' }}>{clipError}</p>}
              {error && <p className="mono text-[12px]" style={{ color: 'var(--clay)' }}>{error}</p>}
            </div>
          )}
```

Keep the existing `dupPrompt` block that follows the form unchanged (it only fires for text).

- [ ] **Step 4: Verify the build type-checks**

Run: `cd frontend && npm run build`
Expected: build succeeds (no TS errors).

- [ ] **Step 5: Manual smoke (dev servers)**

Run backend + frontend dev servers (README "Run locally"), then in the browser: switch to **Video clip**, paste a public mp4 URL (or pick a small local mp4), click **Log clip**, confirm the spinner → a new Journal entry with an inline `<video>` and the diff tags → the briefing refreshes.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/App.tsx
git commit -m "Day 5: intake Text/Clip toggle — upload + URL, client metadata pre-check"
```

---

## Task 9: Env + deploy wiring for OSS/VL

**Files:**
- Modify: `backend/.env.example`
- Modify: `deploy/prep.sh`

- [ ] **Step 1: Document the new env vars in `.env.example`**

In `backend/.env.example`, append:

```
# --- Qwen-VL video understanding (Day 5) ---
QWEN_VL_MODEL=qwen3-vl-plus
QWEN_VL_FPS=2.0
# --- Alibaba OSS for uploaded clips (public-read bucket) ---
OSS_ENDPOINT=https://oss-<region>.aliyuncs.com
OSS_BUCKET=rally-clips
OSS_ACCESS_KEY_ID=LTAI-...
OSS_ACCESS_KEY_SECRET=...
```

- [ ] **Step 2: Ship the OSS/VL vars to the ECS `.env` in `prep.sh`**

In `deploy/prep.sh`, replace the single `printf 'QWENCLOUD_API_KEY=...'` line (the "Writing /opt/rally/backend/.env" step) with a block that also writes any OSS/VL vars present in the local environment:

```bash
echo "==> Writing /opt/rally/backend/.env"
{
  printf 'QWENCLOUD_API_KEY=%s\n' "$QWENCLOUD_API_KEY"
  for v in QWEN_VL_MODEL QWEN_VL_FPS OSS_ENDPOINT OSS_BUCKET OSS_ACCESS_KEY_ID OSS_ACCESS_KEY_SECRET; do
    [ -n "${!v:-}" ] && printf '%s=%s\n' "$v" "${!v}"
  done
} | $SSH_CMD "$ECS_HOST" 'cat > /opt/rally/backend/.env && chmod 600 /opt/rally/backend/.env'
```

- [ ] **Step 3: Verify prep.sh still parses**

Run: `bash -n deploy/prep.sh`
Expected: no output (syntax OK). Actual deploy is done at Task 10 verification / demo prep with the real ECS host.

- [ ] **Step 4: Commit**

```bash
git add backend/.env.example deploy/prep.sh
git commit -m "Day 5: ship QWEN_VL/OSS env vars to the ECS .env via prep.sh"
```

---

## Task 10: Live verification + docs

**Files:**
- Create: `backend/tests/test_video_live.py` (opt-in live test)
- Modify: `PLAN.md` (Day 5 status log)
- Modify: `README.md` (video ingestion + OSS/VL models)

- [ ] **Step 1: Add an opt-in live VL test**

Create `backend/tests/test_video_live.py`:

```python
"""Live Qwen-VL: a real public mp4 → status transitions cleanly. Opt-in (-m live).

Set RALLY_TEST_CLIP_URL to a public tennis .mp4 for a meaningful observation check;
otherwise the test is skipped.
"""

import os

import pytest


@pytest.mark.live
def test_live_video_extraction(client):
    url = os.getenv("RALLY_TEST_CLIP_URL")
    if not url:
        pytest.skip("set RALLY_TEST_CLIP_URL to a public tennis .mp4 to run this")
    resp = client.post("/api/sessions", json={"video_url": url})
    assert resp.status_code == 201
    body = resp.json()
    assert body["source"] == "video"
    assert body["status"] in ("ingested", "failed")  # never crashes; raw-fallback if VL rejects
    if body["status"] == "ingested":
        assert isinstance(body["observations"], list)
```

- [ ] **Step 2: Run the fast suite (live deselected) to confirm nothing regressed**

Run: `cd backend && uv run pytest`
Expected: PASS — full suite green, live test deselected.

- [ ] **Step 3: Live end-to-end against real Qwen-VL + OSS**

With `QWENCLOUD_API_KEY` and the OSS vars in `backend/.env`, and `OSS_ENDPOINT` set to your bucket's region:

```bash
cd backend
RALLY_TEST_CLIP_URL="https://<your-public-tennis>.mp4" uv run pytest -m live -o addopts="" tests/test_video_live.py -v
```

Expected: PASS — real VL call returns and the session ingests (or raw-falls-back cleanly). Also do a manual upload E2E via the dev UI (Task 8 Step 5) with a real local tennis clip to exercise the OSS put + public URL + playback.

- [ ] **Step 4: Update PLAN.md status log**

In `PLAN.md`, under the status log, add a "Day 5 (video ingestion) done" entry summarizing: `qwen.vl_chat` boundary, `extract_video` reusing `parse_observations`, `video.py` (URL pre-flight + OSS upload public-read), `sessions._finalize` refactor + `log_video_session`, exactly-one-source API + `/api/uploads`, client metadata pre-check, Journal `<video>`, env/deploy wiring, and the test counts.

- [ ] **Step 5: Update README**

In `README.md`, document: video as a first-class input (URL or OSS upload), the `qwen3-vl-plus` model + `QWEN_VL_FPS`, the OSS env vars, and the constraint limits. Note the public-read OSS choice and that clip duration/resolution are client-pre-checked + VL-API-enforced.

- [ ] **Step 6: Commit**

```bash
git add backend/tests/test_video_live.py PLAN.md README.md
git commit -m "Day 5: live VL test (opt-in) + document video ingestion in PLAN/README"
```

---

## Self-Review (completed by plan author)

**Spec coverage:** §4 module table → Tasks 1–8; §5 flow (upload + URL) → Tasks 4/5/6; §6 constraints → Task 3 (URL) + Task 6 (`check_upload`) + Task 8 (client pre-check); §7 VL prompt → Task 2; §8 testing → tests across Tasks 1–6 + Task 10 live; §9 frontend → Tasks 7–8; env/deploy → Task 9. All covered.

**Type consistency:** `extract_video(url) -> (list[Observation], str)` used identically in Tasks 2/4. `vl_chat(prompt, video_url, *, system, model, fps)` signature matches its call in `extract_video`. `check_video_url(url)`/`upload_clip(data, filename)`/`find_duplicate_media(conn, url)` names match across API + tests. `Session.source`/`media_ref` added in Task 7 are consumed in Tasks 7–8.

**Notes for the executor:**
- `python-multipart` may be needed for `UploadFile` (Task 6 Step 7 handles it).
- The frontend has no test runner — verification is `npm run build` + manual smoke.
- `OSS_ENDPOINT` in `backend/.env` must be filled with the bucket's region before the upload path works live (creds + bucket already provisioned).
