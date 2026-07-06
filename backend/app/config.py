"""Central config. Everything comes from env vars so local dev and ECS use the same code."""

import os
from pathlib import Path


def _env(name: str, default: str | None = None) -> str:
    value = os.getenv(name, default)
    if value is None:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


QWEN_API_KEY = os.getenv("QWENCLOUD_API_KEY")  # validated lazily in qwen.py so /health works without it
QWEN_BASE_URL = _env("QWEN_BASE_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1")
QWEN_CHAT_MODEL = _env("QWEN_CHAT_MODEL", "qwen3.7-plus")
QWEN_EMBEDDING_MODEL = _env("QWEN_EMBEDDING_MODEL", "text-embedding-v3")

# --- Video ingestion (Day 5) ---
QWEN_VL_MODEL = _env("QWEN_VL_MODEL", "qwen3-vl-plus")  # duration cap ~1hr; qwen-vl-max caps ~40s
QWEN_VL_FPS = float(_env("QWEN_VL_FPS", "2.0"))         # frames sampled/sec → drives token cost

DB_PATH = Path(_env("RALLY_DB_PATH", str(Path(__file__).resolve().parent.parent / "rally.db")))

# Built frontend (frontend/dist) — served by FastAPI in production so ECS runs one process.
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"

# --- Consolidation / decay (PLAN.md §4.1) — one tunable block ---
DECAY_FACTOR = 0.85         # active, unreinforced patterns per run
STRENGTHEN_BOOST = 0.3      # strength += BOOST × (1 − strength)
FADE_FLOOR = 0.25           # strength below this → status 'faded'
NEW_PATTERN_STRENGTH = 0.5  # a fresh pattern's starting strength
EWMA_ALPHA = 0.35           # score ← ALPHA × rating + (1 − ALPHA) × score
FOCUS_MIN_STRENGTH = 0.6    # focus = lowest score with an active pattern ≥ this

# --- Briefing (Day 3) ---
BRIEFING_TOP_PATTERNS = 8   # top active patterns (by strength) fed to the briefing
