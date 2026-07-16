# Rally — AI Tennis Memory Coach

A memory-first AI coach that accumulates a model of *your* tennis game across sessions and
gets sharper every time you play. Built solo for the Qwen Cloud Global AI Hackathon
(MemoryAgent track).

Session 1 gives generic tips; session 8 says something specific and personal. That difference
*is* the product: an episodic → observed -> semantic -> derived three-tier memory that integrates a fast and slow
consolidation loop, where the final dashboard is a window into memory state rather than hand-entered data.

See [PLAN.md](PLAN.md) for the full architecture, design rationale, product shapes.

## Architecture

![Rally architecture: input layer, modality-decoupled ingestion, MemoryAgent core (episodic store, fast pattern loop, slow concept loop, derived state), reasoning, and output](docs/images/arch.png)

Text notes and video clips flow through a modality-decoupled ingestor into one `Observation`
schema. The `MemoryAgent` core runs a fast per-session loop (Qwen matches observations to
patterns; a rule-based state machine judges the transitions) and a slower loop that clusters
patterns into concepts docked to five fixed frameworks. Derived state (stroke scores, framework
health) feeds both the dashboard and a Qwen-reasoned pre-session briefing — nothing on the
dashboard is hand-entered.

## Stack

- **Models (Qwen Cloud API):** `qwen3.7-plus` for extraction / consolidation / briefing,
  `qwen3.5-omni-plus` for video ingestion (fps configurable via
  `QWEN_VL_FPS`).
- **Backend:** Python 3.12 + FastAPI, SQLite (episodic, semantic, scores).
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

## Seed data, inspection & polish loop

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

Quality iteration runs on a separate harness, [backend/scripts/polish.py](backend/scripts/polish.py),
that automates a **seed → inspect → judge → diff → inspect → judge** loop: `inspect` drives
seed (or generated mock) sessions through the full pipeline and snapshots every tier
(extraction, pattern, concept, briefing); `judge` scores a snapshot with a stronger Qwen model
acting as evaluator; `gen` synthesizes mock sessions for other player personas/languages to
test generalization; and `diff` compares two attempts tier-by-tier so a prompt or state-machine
change can be measured, not just eyeballed.

```bash
cd backend
uv run python scripts/polish.py inspect --lessons 15,16,47 --fresh --attempt-id baseline
uv run python scripts/polish.py judge --attempt-id baseline --judge-model qwen-max
uv run python scripts/polish.py gen --persona beginner-cn --count 10 --language cn
uv run python scripts/polish.py diff baseline fix-extraction-prompt
uv run python scripts/polish.py report                                    # markdown summary across attempts
```

## Deploy (Alibaba Cloud ECS)

One-time server prep: `deploy/prep.sh`; after that every deploy is:

```bash
ECS_HOST=ecs-user@<instance-ip> ECS_SSH_KEY=~/.ssh/key.pem ./deploy/deploy.sh
```

The frontend is built locally and rsynced, so the server needs only `uv` — no node.
Config comes from `/opt/rally/backend/.env` (see [backend/.env.example](backend/.env.example)).

**Finally, welcome to use our beta version here**: http://8.149.134.170/

**Wishing you progress! 🍀**
