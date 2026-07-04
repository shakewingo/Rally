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
  `text-embedding-v3` for retrieval, `qwen-vl-max` for video ingestion (stretch).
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
```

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
job reads only new observations and emits strict JSON ops (`strengthen / decay / new_pattern`)
that code applies mechanically, and every run is logged to `consolidation_runs` — so decay is
mechanical, memory is replayable, and every briefing is traceable to the observations that
produced it.
