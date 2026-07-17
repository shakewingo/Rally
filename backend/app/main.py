"""Rally backend — FastAPI app.

Day 0 skeleton: health check, DB init, one live Qwen call, and static serving of the
built frontend so a single uvicorn process runs the whole product on ECS.
"""

import logging
import sqlite3
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator, model_validator

from . import beta, config, db, ingest, qwen, translate
from .agent import MemoryAgent
from .budget import budget

logger = logging.getLogger("rally")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler()],
        force=True,  # override any uvicorn-configured handlers
    )
    db.init_control_db()  # per-user data DBs are created lazily by db.get_db
    yield


app = FastAPI(title="Rally", lifespan=lifespan, dependencies=[Depends(beta.require_beta)])


@app.exception_handler(qwen.BudgetExceededError)
async def _budget_exceeded_handler(request: Request, exc: qwen.BudgetExceededError):
    return JSONResponse(
        status_code=429,
        content={"detail": "Daily token budget reached. Please try again tomorrow."},
    )


def get_agent(
    conn: sqlite3.Connection = Depends(db.get_db),
    user_id: str = Depends(beta.get_current_user_id),
) -> MemoryAgent:
    """Request-scoped MemoryAgent bound to the per-request, per-user connection."""
    return MemoryAgent(conn, user_id)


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
        "credentials": {
            "oss_id_set": bool(config.OSS_ACCESS_KEY_ID),
            "oss_secret_set": bool(config.OSS_ACCESS_KEY_SECRET),
            "mt_configured": bool(config.QWEN_API_KEY),
        },
    }


@app.get("/api/health/mt")
def health_mt():
    """Quick diagnostic: test Qwen-MT with a one-word ping."""
    if not config.QWEN_API_KEY:
        return {"status": "no_credentials"}
    try:
        translated = qwen.mt_translate("hello", terms=translate.TENNIS_GLOSSARY)
        return {"status": "ok", "model": config.QWEN_MT_MODEL, "translated": translated}
    except Exception as exc:
        logger.exception("MT health check failed")
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}


class InviteIn(BaseModel):
    code: str


@app.post("/api/invite/validate")
def validate_invite(body: InviteIn, response: Response, conn: sqlite3.Connection = Depends(db.get_control_db)):
    """Validate an invite code; on success set a signed beta cookie."""
    if not beta.validate_code(conn, body.code.strip()):
        raise HTTPException(status_code=403, detail="Invalid or exhausted invite code")
    response.set_cookie(
        key=beta.COOKIE_NAME,
        value=beta.sign_token(body.code.strip()),
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 24 * 30,  # 30 days
    )
    return {"ok": True}


@app.get("/api/admin/usage")
def admin_usage():
    """Beta monitoring: today's token spend against the daily budget."""
    return budget.snapshot()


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
def create_session(body: SessionIn, agent: MemoryAgent = Depends(get_agent)):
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
            dups = agent.episodes.find_duplicate_media(body.video_url)
            if dups:
                raise HTTPException(
                    status_code=409,
                    detail={"message": "You already logged this clip.", "duplicates": dups},
                )
        session_id = agent.episodes.log_video_session(body.video_url, body.played_at)
        return agent.episodes.get_session(session_id)

    if not body.force:
        duplicates = agent.episodes.find_duplicates(body.note)
        if duplicates:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "This looks identical to a session you already logged.",
                    "duplicates": duplicates,
                },
            )
    session_id = agent.episodes.log_session(body.note, body.played_at)
    return agent.episodes.get_session(session_id)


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
def list_sessions(agent: MemoryAgent = Depends(get_agent)):
    return agent.episodes.list_sessions()


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: int, agent: MemoryAgent = Depends(get_agent)):
    """Delete a session and re-derive all memory from remaining episodes."""
    return agent.delete_session(session_id)


@app.post("/api/sessions/{session_id}/retry")
def retry_session(session_id: int, agent: MemoryAgent = Depends(get_agent)):
    """Re-run extraction on a failed video session; returns the updated session."""
    try:
        return agent.episodes.retry_session(session_id)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@app.post("/api/consolidate")
def consolidate_endpoint(agent: MemoryAgent = Depends(get_agent)):
    """Consolidate sessions past the cursor into patterns + scores; returns the diff."""
    return agent.consolidator.run_pattern()


@app.post("/api/concepts/consolidate")
def consolidate_concepts_endpoint(agent: MemoryAgent = Depends(get_agent)):
    """Slow loop: cluster unclustered patterns into framework concepts; returns the diff."""
    return agent.consolidator.run_concepts()


@app.get("/api/frameworks")
def get_frameworks(agent: MemoryAgent = Depends(get_agent)):
    """Framework axis: per-framework health / band / trend + its concept tree (§7)."""
    return agent.framework_health()


@app.get("/api/concepts")
def get_concepts(agent: MemoryAgent = Depends(get_agent)):
    """The emergent framework → concept → pattern tree (Scout Report hierarchy)."""
    return agent.list_concepts()


@app.get("/api/patterns")
def get_patterns(include_faded: bool = False, agent: MemoryAgent = Depends(get_agent)):
    """Scouting Report: active + resolved patterns (faded hidden unless include_faded)."""
    return agent.list_patterns(include_faded=include_faded)


@app.get("/api/scores")
def get_scores(agent: MemoryAgent = Depends(get_agent)):
    """Dashboard: six dimension scores + overall + weekly streak."""
    scores = agent.get_scores()
    scores["streak"] = agent.episodes.week_streak()
    return scores


@app.get("/api/focus")
def get_focus(agent: MemoryAgent = Depends(get_agent)):
    """Dual-axis focus: weakest stroke dimension + lowest-health framework."""
    return agent.get_focus()


@app.post("/api/briefing")
def create_briefing(agent: MemoryAgent = Depends(get_agent)):
    """Generate a pre-session briefing from current memory; stores + returns it."""
    return agent.brief()


@app.get("/api/briefing")
def read_briefing(agent: MemoryAgent = Depends(get_agent)):
    """The latest stored briefing (or null)."""
    return agent.latest_brief()


# ---- Translation proxy (CORS workaround) -----------------------------------------


class TranslateIn(BaseModel):
    texts: list[str]


@app.post("/api/translate")
def translate_endpoint(body: TranslateIn):
    """Proxy to Qwen-MT: translate free-form AI prose to Chinese with the tennis glossary."""
    return {"translations": translate.translate_texts(body.texts)}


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
