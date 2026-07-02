"""Rally backend — FastAPI app.

Day 0 skeleton: health check, DB init, one live Qwen call, and static serving of the
built frontend so a single uvicorn process runs the whole product on ECS.
"""

import sqlite3
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, db, qwen


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="Rally", lifespan=lifespan)


@app.get("/api/health")
def health(conn: sqlite3.Connection = Depends(db.get_db)):
    tables = [
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    ]
    cursor = conn.execute("SELECT value FROM meta WHERE key='consolidation_cursor'").fetchone()
    return {
        "status": "ok",
        "db": str(config.DB_PATH),
        "tables": tables,
        "consolidation_cursor": int(cursor["value"]) if cursor else None,
    }


@app.get("/api/hello-qwen")
def hello_qwen():
    """Day 0 smoke test: prove a live Qwen call works end-to-end through the backend."""
    reply = qwen.chat(
        "In one sentence, greet a tennis player whose AI memory coach just came online.",
        model=config.QWEN_CHAT_MODEL,
    )
    return {"model": config.QWEN_CHAT_MODEL, "reply": reply}


# ---- Static frontend (production) -------------------------------------------------
# In dev the Vite server proxies /api to us; in prod we serve frontend/dist ourselves.
if config.FRONTEND_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        candidate = config.FRONTEND_DIST / path
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(config.FRONTEND_DIST / "index.html")
