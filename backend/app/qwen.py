"""Thin Qwen client wrapper (OpenAI-compatible DashScope endpoint).

All model calls in the app go through here so model choice, retries, and
token accounting live in one place.
"""

from functools import lru_cache

from openai import OpenAI

from . import config


@lru_cache(maxsize=1)
def client() -> OpenAI:
    if not config.QWEN_API_KEY:
        raise RuntimeError("QWENCLOUD_API_KEY is not set")
    return OpenAI(api_key=config.QWEN_API_KEY, base_url=config.QWEN_BASE_URL)


def chat(prompt: str, *, system: str | None = None, model: str | None = None) -> str:
    """Single-turn chat completion; returns the text content."""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    completion = client().chat.completions.create(
        model=model or config.QWEN_CHAT_MODEL,
        messages=messages,
    )
    return completion.choices[0].message.content


def embed(texts: list[str], *, model: str | None = None) -> list[list[float]]:
    """Embeddings for retrieval (Day 3)."""
    response = client().embeddings.create(
        model=model or config.QWEN_EMBEDDING_MODEL,
        input=texts,
    )
    return [item.embedding for item in response.data]
