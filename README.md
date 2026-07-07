# Rally — AI Tennis Memory Coach

A memory-first AI coach that accumulates a model of *your* tennis game across sessions and
gets sharper every time you play. Built solo for the Qwen Cloud Global AI Hackathon
(MemoryAgent track).

Session 1 gives generic tips; session 8 says something specific and personal. That difference
*is* the product: an episodic → semantic → derived three-tier memory with a consolidation +
decay loop, where the dashboard is a window into memory state rather than hand-entered data.

See [PLAN.md](PLAN.md) for the full architecture, data shapes, and design rationale.

## Stack

- **Models (Qwen Cloud API):** `qwen3.7-plus` for extraction / consolidation / briefing,
  `text-embedding-v3` for retrieval, `qwen3-vl-plus` for video ingestion (fps configurable via
  `QWEN_VL_FPS`).
- **Backend:** Python 3.12 + FastAPI, SQLite (episodic, semantic, scores, embeddings).
- **Frontend:** React + Vite + Tailwind + Recharts.
- **Deploy:** single Alibaba Cloud ECS instance; FastAPI serves the built frontend, so one
  uvicorn process runs the whole product.

## Run locally

Backend (needs `uv` and a DashScope key):

```bash
cd backend
cp .env.example .env   # put your real QWENCLOUD_API_KEY in .env, or export it
uv run uvicorn app.main:app --reload --port 8000
```

Frontend dev server (proxies `/api` to the backend):

```bash
cd frontend
npm install
npm run dev            # http://localhost:5173
```

Production mode locally (FastAPI serves the built frontend at :8000):

```bash
cd frontend && npm run build
cd ../backend && uv run uvicorn app.main:app --port 8000
```

Smoke test: `GET /api/health` (DB + schema), `GET /api/hello-qwen` (live model call).

## Tests

```bash
cd backend
uv run pytest                          # fast suite — LLM faked, no key needed
uv run pytest -m live -o addopts=""    # + live Qwen integration tests
```

See [backend/tests/README.md](backend/tests/README.md) for what's covered and the
conventions (TDD, mock only at the model boundary, `live` marker).

## Seed data

`data/seed_sessions.jsonl` holds 67 real coaching notes (cleaned by
[data/build_seed.py](data/build_seed.py), dates mocked to ~2 lessons/week). Replay them
through the live ingestion API:

```bash
cd backend
uv run python scripts/seed.py --limit 5          # cheap test against localhost:8000
uv run python scripts/seed.py                    # full corpus (67 Qwen calls)
uv run python scripts/seed.py --lessons 15,31,44,55,70,88 --consolidate   # curated demo, evolving memory
uv run python scripts/seed.py --consolidate      # full corpus through the memory loop
```

`--consolidate` runs `POST /api/consolidate` after each session, so memory evolves
incrementally (one `consolidation_runs` row per session); `--lessons` replays only the
listed lesson numbers, for a tight demo arc.

## Deploy (Alibaba Cloud ECS)

One-time server prep: `deploy/prep.sh`; after that every deploy is:

```bash
ECS_HOST=ecs-user@<instance-ip> ECS_SSH_KEY=~/.ssh/key.pem ./deploy/deploy.sh
```

The frontend is built locally and rsynced, so the server needs only `uv` — no node.
Config comes from `/opt/rally/backend/.env` (see [backend/.env.example](backend/.env.example)).

## Memory design (one paragraph)

Consolidation follows the cursor + append-only-truth + derived-views pattern used by
production agent frameworks: episodic sessions are immutable, a cursor-based consolidation
job reads only new observations and emits strict JSON ops
(`new_patterns / strengthen / resolve / session_ratings`) that code applies mechanically, and
every run is logged to `consolidation_runs` — so decay is mechanical, memory is replayable, and
every briefing is traceable to the observations that produced it.

### Memory core (Day 2)

After a session is logged, `POST /api/consolidate` runs the reflection step: a single Qwen call
proposes ops against the current patterns; [backend/app/memory.py](backend/app/memory.py) applies
the strength math deterministically (decay `×0.85`, strengthen `+=0.3×(1−s)`, fade floor `0.25`,
new `0.5`) and updates EWMA dimension scores (`0.35×rating + 0.65×score`). It is cursor-based
(reads only sessions past `meta.consolidation_cursor`), idempotent, and failure-safe (a bad model
reply is logged and skipped, never corrupting memory). Read it back via `GET /api/patterns` (the
Scouting Report — active + resolved, faded hidden unless `?include_faded=1`) and `GET /api/scores`
(dimension scores + overall + current focus). The consolidation constants live in one tunable
block in [backend/app/config.py](backend/app/config.py).

### Briefing (Day 3)

`POST /api/briefing` assembles a bounded memory packet — top patterns by strength, the six
dimension scores with deltas, the current focus, and any resolved weaknesses — purely from the
consolidated tables (no raw logs, no embeddings), then makes one Qwen reasoning call to write a
short pre-session briefing. It's stored to `briefings` with the exact context it used
(`context_json`), so every briefing is traceable to the memory that produced it. `GET /api/briefing`
returns the latest. Thin memory yields generic advice; rich memory yields specific advice — the
same code, which is the "session 1 vs session 8" demo.

### Dashboard (Day 4)

One React screen (warm-paper aesthetic, Instrument Sans + IBM Plex Mono) that renders memory
state — nothing is hand-entered. A radar + per-dimension scores with deltas, an overall ring, a
weekly streak, and the current focus come from `/api/scores`; the **Scout Report** groups patterns
by status (active / faded / resolved) and tags each with its lifecycle state
(`new` / `strengthened` / `fading` / `faded` / `resolved`) derived from `patterns.last_change` +
`status`, with a "see active only" toggle; the **Journal** shows each entry (note or clip) with the
consolidation diff that session produced (`/api/sessions` joins `consolidation_runs`); the briefing
card sits on top. `fading` is precise — active but declining in the latest run, disjoint from `faded`
(crossed the floor) — not a heuristic.

### Video ingestion (Day 5)

A clip is a first-class input alongside a text note — pasted as a public URL or uploaded as a
file — and flows through the exact same `Observation` schema and memory loop, no special-casing
downstream. [backend/app/qwen.py](backend/app/qwen.py)'s `vl_chat` sends the whole clip to
`qwen3-vl-plus` (frame sampling rate tunable via `QWEN_VL_FPS`, default 2.0 fps); the VL prompt
in `backend/prompts/video_extraction_*.jinja` returns the same JSON contract as the text
extractor, so `parse_observations` is reused verbatim ([backend/app/ingest.py](backend/app/ingest.py)'s
`extract_video`).

[backend/app/video.py](backend/app/video.py) owns the clip-intake constraints — mp4/mov/m4v/webm
containers, ≤ 60s, ≤ 100 MB, 480–2560px — enforced in layers: the frontend does a client-side
`<video>.loadedmetadata` pre-check before any upload spend; a pasted URL gets a cheap
scheme/extension/HEAD pre-flight (`check_video_url`, warn-allow on HEAD failure since presigned
OSS URLs are signed for GET and reject HEAD); duration and resolution ultimately can't be read
from a link, so those are enforced by the VL API itself, with the raw-fallback safety net
(`sessions.log_video_session`) catching anything that slips through. `POST /api/uploads` puts an
uploaded file straight to Alibaba OSS (`upload_clip`, public-read ACL, original container
preserved) and hands back a `video_url` to log via `POST /api/sessions`; OSS access is configured
via `OSS_ENDPOINT` / `OSS_BUCKET` / `OSS_ACCESS_KEY_ID` / `OSS_ACCESS_KEY_SECRET` (see
[backend/.env.example](backend/.env.example)), lazily so the text-only path never needs them.
Public-read was chosen over presigned GET so the Journal's inline `<video>` can play the clip
directly with no token dance. The env vars ship to the ECS instance via `deploy/prep.sh`
alongside `QWENCLOUD_API_KEY`.

