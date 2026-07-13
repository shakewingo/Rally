"""Rally backend — FastAPI app.

Day 0 skeleton: health check, DB init, one live Qwen call, and static serving of the
built frontend so a single uvicorn process runs the whole product on ECS.
"""

import logging
import sqlite3
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator, model_validator

from . import config, db, ingest, qwen
from .agent import MemoryAgent

logger = logging.getLogger("rally")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler()],
        force=True,  # override any uvicorn-configured handlers
    )
    db.init_db()
    yield


app = FastAPI(title="Rally", lifespan=lifespan)


def get_agent(conn: sqlite3.Connection = Depends(db.get_db)) -> MemoryAgent:
    """Request-scoped MemoryAgent bound to the per-request connection."""
    return MemoryAgent(conn)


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
            "alimt_id_set": bool(config.ALIMT_ACCESS_KEY_ID),
            "alimt_secret_set": bool(config.ALIMT_ACCESS_KEY_SECRET),
            "mt_configured": bool(config.ALIMT_ACCESS_KEY_ID and config.ALIMT_ACCESS_KEY_SECRET),
        },
    }


@app.get("/api/health/mt")
def health_mt():
    """Quick diagnostic: test the Alibaba MT SDK with a one-word ping."""
    import json

    if not config.ALIMT_ACCESS_KEY_ID or not config.ALIMT_ACCESS_KEY_SECRET:
        return {"status": "no_credentials"}

    from aliyunsdkcore.client import AcsClient
    from aliyunsdkalimt.request.v20181012 import TranslateGeneralRequest

    client = AcsClient(
        config.ALIMT_ACCESS_KEY_ID,
        config.ALIMT_ACCESS_KEY_SECRET,
        config.ALIMT_REGION,
    )
    try:
        req = TranslateGeneralRequest.TranslateGeneralRequest()
        req.set_SourceLanguage("en")
        req.set_TargetLanguage("zh")
        req.set_SourceText("hello")
        req.set_FormatType("text")
        req.set_Scene("general")
        req.set_method("POST")
        resp = client.do_action_with_exception(req)
        data = json.loads(resp)
        return {
            "status": "ok",
            "code": data.get("Code"),
            "translated": data.get("Data", {}).get("Translated"),
            "detected_language": data.get("Data", {}).get("DetectedLanguage"),
        }
    except Exception as exc:
        logger.exception("MT health check failed")
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}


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
    return agent.memory.framework_health()


@app.get("/api/concepts")
def get_concepts(agent: MemoryAgent = Depends(get_agent)):
    """The emergent framework → concept → pattern tree (Scout Report hierarchy)."""
    return agent.memory.list_concepts()


@app.get("/api/patterns")
def get_patterns(include_faded: bool = False, agent: MemoryAgent = Depends(get_agent)):
    """Scouting Report: active + resolved patterns (faded hidden unless include_faded)."""
    return agent.memory.list_patterns(include_faded=include_faded)


@app.get("/api/scores")
def get_scores(agent: MemoryAgent = Depends(get_agent)):
    """Dashboard: six dimension scores + overall + weekly streak."""
    scores = agent.memory.get_scores()
    scores["streak"] = agent.episodes.week_streak()
    return scores


@app.get("/api/focus")
def get_focus(agent: MemoryAgent = Depends(get_agent)):
    """Dual-axis focus: weakest stroke dimension + lowest-health framework."""
    return agent.memory.get_focus()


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
def translate(body: TranslateIn):
    """Proxy to Alibaba Cloud Machine Translation. Uses ThreadPoolExecutor for speed."""
    import json
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from aliyunsdkcore.client import AcsClient
    from aliyunsdkalimt.request.v20181012 import TranslateGeneralRequest

    texts = body.texts
    if not texts:
        return {"translations": []}

    if not config.ALIMT_ACCESS_KEY_ID or not config.ALIMT_ACCESS_KEY_SECRET:
        print("RALLY-MT: no credentials — ALIMT_ACCESS_KEY_ID or OSS_ACCESS_KEY_ID missing", flush=True)
        return {"translations": texts}

    # One client per request (reused across chunks and retries).
    client = AcsClient(
        config.ALIMT_ACCESS_KEY_ID,
        config.ALIMT_ACCESS_KEY_SECRET,
        config.ALIMT_REGION,
    )

    sep = "\n\n---\n\n"

    def _call(text: str, retries: int = 2) -> str:
        for attempt in range(retries + 1):
            try:
                req = TranslateGeneralRequest.TranslateGeneralRequest()
                req.set_SourceLanguage("auto")
                req.set_TargetLanguage("zh")
                req.set_SourceText(text)
                req.set_FormatType("text")
                req.set_Scene("general")
                req.set_method("POST")
                resp = client.do_action_with_exception(req)
                data = json.loads(resp)
                translated = data.get("Data", {}).get("Translated", "")
                return translated if translated else text
            except Exception:
                logger.exception(
                    "Alibaba MT call failed (attempt %s/%s, text len=%s)",
                    attempt + 1, retries + 1, len(text),
                )
                if attempt == retries:
                    return text
        return text

    # Split into chunks of ~4000 chars
    chunks: list[tuple[list[str], list[int]]] = []
    current_chunk: list[str] = []
    current_indices: list[int] = []
    current_len = 0

    for i, text in enumerate(texts):
        if current_len + len(text) > 4000 and current_chunk:
            chunks.append((current_chunk, current_indices))
            current_chunk = []
            current_indices = []
            current_len = 0
        current_chunk.append(text)
        current_indices.append(i)
        current_len += len(text)
    if current_chunk:
        chunks.append((current_chunk, current_indices))

    results: dict[int, str] = {}

    def _do_chunk(chunk: list[str], indices: list[int]) -> None:
        joined = sep.join(chunk)
        translated = _call(joined)
        parts = [p.strip() for p in translated.split(sep)]
        if len(parts) == len(chunk):
            for i, part in zip(indices, parts):
                results[i] = part
        else:
            for i, text in zip(indices, chunk):
                results[i] = _call(text)

    # Use at most 3 concurrent workers to avoid rate limiting
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(_do_chunk, c, idx) for c, idx in chunks]
        for future in as_completed(futures):
            future.result()  # exceptions already handled in _call

    return {"translations": [results.get(i, text) for i, text in enumerate(texts)]}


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
