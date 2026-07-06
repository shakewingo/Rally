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


def chat(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    thinking: bool = False,
) -> str:
    """Single-turn chat completion; returns the text content.

    Thinking mode is OFF by default: Qwen3 models otherwise burn ~1-2k hidden
    reasoning tokens per call (~35s and ~75x the output cost for short replies).
    Pass thinking=True only where reasoning quality is worth that.
    """
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    completion = client().chat.completions.create(
        model=model or config.QWEN_CHAT_MODEL,
        messages=messages,
        extra_body={"enable_thinking": thinking},
    )
    return completion.choices[0].message.content


def _build_vl_messages(
    prompt: str, video_url: str, *, system: str | None = None, fps: float = 2.0
) -> list[dict]:
    """Build a multimodal message list carrying a whole-video content part."""
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append(
        {
            "role": "user",
            "content": [
                {"type": "video_url", "video_url": {"url": video_url}, "fps": fps},
                {"type": "text", "text": prompt},
            ],
        }
    )
    return messages


def vl_chat(
    prompt: str,
    video_url: str,
    *,
    system: str | None = None,
    model: str | None = None,
    fps: float = 2.0,
) -> str:
    """Single-turn multimodal completion over a video clip; returns the text content."""
    completion = client().chat.completions.create(
        model=model or config.QWEN_VL_MODEL,
        messages=_build_vl_messages(prompt, video_url, system=system, fps=fps),
    )
    return completion.choices[0].message.content


def embed(texts: list[str], *, model: str | None = None) -> list[list[float]]:
    """Embeddings for retrieval (Day 3)."""
    response = client().embeddings.create(
        model=model or config.QWEN_EMBEDDING_MODEL,
        input=texts,
    )
    return [item.embedding for item in response.data]
