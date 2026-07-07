"""Rally backend — FastAPI app.

Day 0 skeleton: health check, DB init, one live Qwen call, and static serving of the
built frontend so a single uvicorn process runs the whole product on ECS.
"""

import sqlite3
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator, model_validator

from . import briefing, config, consolidate, db, ingest, memory, qwen, sessions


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


@app.post("/api/sessions", status_code=201)
def create_session(body: SessionIn, conn: sqlite3.Connection = Depends(db.get_db)):
    """Log a session (text note or video clip). Extraction failure still stores the row (201).

    Text: an exact-duplicate note (whitespace-normalized) → 409 unless `force`.
    Video: a bad clip URL → 422 (no row, no VL call); a re-logged clip URL → 409 unless `force`.
    """
    if body.video_url is not None:
        try:
            ingest.check_video_url(body.video_url)
        except ingest.VideoConstraintError as e:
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


@app.post("/api/uploads", status_code=201)
async def upload_clip(file: UploadFile = File(...)):
    """Upload an mp4 clip to OSS; returns {video_url} to POST to /api/sessions."""
    data = await file.read()
    try:
        url = ingest.upload_clip(data, file.filename or "clip.mp4")
    except ingest.VideoConstraintError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"video_url": url}


@app.get("/api/sessions")
def list_sessions(conn: sqlite3.Connection = Depends(db.get_db)):
    return sessions.list_sessions(conn)


@app.post("/api/consolidate")
def consolidate_endpoint(conn: sqlite3.Connection = Depends(db.get_db)):
    """Consolidate sessions past the cursor into patterns + scores; returns the diff."""
    return consolidate.run_consolidation(conn)


@app.get("/api/patterns")
def get_patterns(include_faded: bool = False, conn: sqlite3.Connection = Depends(db.get_db)):
    """Scouting Report: active + resolved patterns (faded hidden unless include_faded)."""
    return memory.list_patterns(conn, include_faded=include_faded)


@app.get("/api/scores")
def get_scores(conn: sqlite3.Connection = Depends(db.get_db)):
    """Dashboard: six dimension scores + overall + current focus + weekly streak."""
    scores = memory.get_scores(conn)
    scores["streak"] = sessions.week_streak(conn)
    return scores


@app.post("/api/briefing")
def create_briefing(conn: sqlite3.Connection = Depends(db.get_db)):
    """Generate a pre-session briefing from current memory; stores + returns it."""
    return briefing.generate_briefing(conn)


@app.get("/api/briefing")
def read_briefing(conn: sqlite3.Connection = Depends(db.get_db)):
    """The latest stored briefing (or null)."""
    return briefing.latest_briefing(conn)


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
