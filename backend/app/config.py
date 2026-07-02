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

DB_PATH = Path(_env("RALLY_DB_PATH", str(Path(__file__).resolve().parent.parent / "rally.db")))

# Built frontend (frontend/dist) — served by FastAPI in production so ECS runs one process.
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
