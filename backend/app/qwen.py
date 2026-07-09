"""Qwen client wrapper (OpenAI-compatible DashScope endpoint) + prompt rendering.

All model calls and prompt template loading go through here so model choice,
retries, token accounting, and prompt editing live in one place.
"""

from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from openai import OpenAI

from . import config

_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

_env = Environment(
    loader=FileSystemLoader(_PROMPTS_DIR),
    trim_blocks=True,
    lstrip_blocks=True,
    undefined=StrictUndefined,
    keep_trailing_newline=False,
)


def render_prompt(name: str, **context) -> str:
    """Render a prompt template by filename (e.g. 'briefing_system.jinja')."""
    return _env.get_template(name).render(**context).strip()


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

    Temperature is pinned at 0.1 for reproducibility (was 1.0 default, which caused
    high output variance across runs). Pass thinking=True for structured tasks where
    chain-of-thought reasoning quality is worth the ~35s latency cost.
    """
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    completion = client().chat.completions.create(
        model=model or config.QWEN_CHAT_MODEL,
        messages=messages,
        temperature=0.1,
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
    """Embeddings for retrieval"""
    response = client().embeddings.create(
        model=model or config.QWEN_EMBEDDING_MODEL,
        input=texts,
    )
    return [item.embedding for item in response.data]
