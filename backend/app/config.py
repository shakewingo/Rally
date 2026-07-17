"""Central config. Everything comes from env vars so local dev and ECS use the same code."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _env(name: str, default: str | None = None) -> str:
    value = os.getenv(name, default)
    if value is None:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


QWEN_API_KEY = os.getenv("QWENCLOUD_API_KEY")  # validated lazily in qwen.py so /health works without it
QWEN_BASE_URL = _env("QWEN_BASE_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1")
QWEN_CHAT_MODEL = _env("QWEN_CHAT_MODEL", "qwen3.7-plus")
QWEN_EMBEDDING_MODEL = _env("QWEN_EMBEDDING_MODEL", "text-embedding-v3")
QWEN_MT_MODEL = _env("QWEN_MT_MODEL", "qwen-mt-plus")  # purpose-built translation model

# --- Video ingestion  ---
QWEN_VL_MODEL = _env("QWEN_VL_MODEL", "qwen3-vl-235b-a22b-instruct")  # best cost-effective choice
QWEN_VL_JUDGE_MODEL = _env("QWEN_VL_JUDGE_MODEL", "qwen3.5-omni-plus")  # judge: reliable multimodal evaluator
QWEN_VL_FPS = float(_env("QWEN_VL_FPS", "30.0"))         # frames sampled/sec → drives token cost

# --- Beta monitoring: daily token budget (redesign: beta launch §2.2) ---
DAILY_TOKEN_BUDGET = int(os.getenv("DAILY_TOKEN_BUDGET", "1000000"))   # tokens/day across all LLM calls
TOKEN_BUDGET_WARN_RATIO = float(os.getenv("TOKEN_BUDGET_WARN_RATIO", "0.8"))  # log a warning past this fraction

# Video constraints — hard = reject; soft = demo guardrail (VL API enforces the rest).
VIDEO_ALLOWED_EXTS = (".mp4", ".mov", ".m4v", ".webm")  # common containers Qwen-VL accepts
VIDEO_CONTENT_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime",
                       ".m4v": "video/x-m4v", ".webm": "video/webm"}  # for OSS put + playback
VIDEO_MAX_MB = 100              # hard: exact on upload; HEAD Content-Length on URL
VIDEO_MAX_SECONDS = 60          # within qwen3-vl-plus's range; caps cost/latency (client-checked)
VIDEO_MIN_DIM = 480             # resolution sweet-spot floor (soft, client-hinted)
VIDEO_MAX_DIM = 2560            # resolution sweet-spot ceiling (soft, client-hinted)

# --- Alibaba OSS (video clips) — lazy so text-only runs without them ---
OSS_ENDPOINT = os.getenv("OSS_ENDPOINT")
OSS_BUCKET = os.getenv("OSS_BUCKET")
OSS_ACCESS_KEY_ID = os.getenv("OSS_ACCESS_KEY_ID")
OSS_ACCESS_KEY_SECRET = os.getenv("OSS_ACCESS_KEY_SECRET")
OSS_UPLOAD_TIMEOUT = int(_env("OSS_UPLOAD_TIMEOUT", "180"))  # per-request seconds; large clips over a slow link exceed oss2's 60s default

# Control DB: invite_codes only, global (not per-user).
DB_PATH = Path(_env("RALLY_DB_PATH", str(Path(__file__).resolve().parent.parent / "rally.db")))

# Per-user data dir: each redeemed invite code gets its own rally_<code>.db here.
DATA_DIR = Path(_env("RALLY_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data" / "users")))

# Identity used when the beta gate is off (local dev, tests, scripts), and as the
# fallback for exempt paths hit without a cookie (e.g. /api/health).
DEV_USER_ID = "local"

# Built frontend (frontend/dist) — served by FastAPI in production so ECS runs one process.
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"

# --- Consolidation / decay (PLAN.md §4.1) — one tunable block ---
DECAY_FACTOR = 0.85         # active, unreinforced patterns per run
STRENGTHEN_BOOST = 0.3      # severity += BOOST × (1 − severity)
FADE_FLOOR = 0.25           # severity below this → status 'faded'
NEW_PATTERN_SEVERITY = 0.5  # a fresh pattern's starting severity
EWMA_ALPHA = 0.35           # score ← ALPHA × rating + (1 − ALPHA) × score

# --- State machine gates (redesign §5.4) ---
RESOLVE_IMPROVEMENTS_K = 2   # improvements to confirm a weakness resolved
RESOLVE_SILENT_RUNS_S = 2    # runs with no fresh issue to confirm resolved
REMINDER_ONLY_DECAY_M = 3    # reminder-only runs before a held pattern starts to fade

# --- Slow loop: concept consolidation (redesign §6) ---
CONCEPT_CADENCE_N = 5        # run the slow loop every N sessions ...
CONCEPT_UNCLUSTERED_MIN = 3  # ... OR when this many active patterns are still unclustered
CONCEPT_NEW_MIN_MEMBERS = 1  # min patterns to spawn a new concept (v1: no merge/split)

# --- Beta access control (beta launch §2.1) ---
BETA_GATE_ENABLED = os.getenv("BETA_GATE_ENABLED", "").lower() in ("1", "true", "yes")
INVITE_TOKEN_SECRET = os.getenv("INVITE_TOKEN_SECRET", "dev-insecure-secret-change-me")
FEEDBACK_URL = os.getenv("FEEDBACK_URL", "")  # Tally/Forms/问卷星 link; empty hides the button

# --- Briefing  ---
BRIEFING_TOP_PATTERNS = 8   # top active patterns (by severity) fed to the briefing
