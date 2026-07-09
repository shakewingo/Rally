# Rally backend tests

All backend unit / API / regression tests live in this folder. Frontend has no test
suite (hackathon scope) — the built SPA is exercised by the API tests' serving checks
and manual verification.

## Run

```bash
cd backend
uv run pytest              # fast suite — no network, no API key needed
uv run pytest -m live -o addopts=""   # + live Qwen integration tests (needs QWENCLOUD_API_KEY)
```

The fast suite fakes the LLM at the `qwen.chat` seam (the one unavoidable mock);
everything else — FastAPI stack, SQLite, parsing, fallback paths — is real. Live tests
are marked `@pytest.mark.live` and deselected by default so CI/local runs stay free
and fast.

## What's here

| File | Covers |
|---|---|
| `conftest.py` | Isolated per-test SQLite DB (tmp path) + `TestClient` with lifespan |
| `test_ingest.py` | `parse_observations`: JSON contract, fence-stripping, `observations`-key unwrap, stroke coercion to `general`, confidence clamping/default, garbage → `IngestError` |
| `test_sessions_api.py` | `POST /api/sessions` stores note + observations; raw-fallback keeps the note on extraction failure (201, `status='failed'`); empty-note 422; journal order; prompt receives the note; live end-to-end extraction (`-m live`) |
| `test_db.py` | Regression: request-scoped SQLite connections must survive FastAPI threadpool thread-switching (`check_same_thread=False`) — was intermittent 500s in production |

## Conventions going forward

- **TDD**: new behavior gets a failing test first (RED → GREEN); bug fixes get a
  regression test that reproduces the bug before the fix (see `test_db.py`).
- **Mock only at the model boundary** (`qwen.chat` / `qwen.embed`). Never mock our own
  code or the DB.
- **Live tests** (`@pytest.mark.live`) for anything that must be proven against the real
  Qwen API; keep them cheap and few.
- Day 2+ suites follow the same split: consolidation severity math (pure code — unit
  tests), consolidation ops application (API tests with faked LLM JSON), one live
  consolidation sanity check.
