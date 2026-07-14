"""Qwen client wrapper (OpenAI-compatible DashScope endpoint) + prompt rendering.

All model calls and prompt template loading go through here so model choice,
retries, token accounting, and prompt editing live in one place.
"""

import logging
import time
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from openai import APIStatusError, APITimeoutError, APIConnectionError, OpenAI

from . import config
from .budget import budget

logger = logging.getLogger(__name__)

# Transient errors worth a retry — server-side hiccups, network blips, rate limits.
_RETRYABLE = (APITimeoutError, APIConnectionError)

VL_TIMEOUT = 180  # seconds — generous enough for a 60s clip through a busy VL endpoint
VL_MAX_RETRIES = 3


class BudgetExceededError(RuntimeError):
    """Raised when the daily token budget is already spent at call time."""


def _check_budget() -> None:
    if budget.remaining() <= 0:
        raise BudgetExceededError("Daily token budget reached")


def _charge(completion) -> None:
    """Record a completion's token usage against the daily budget (best-effort)."""
    usage = getattr(completion, "usage", None)
    budget.consume(getattr(usage, "total_tokens", 0) or 0)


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
    _check_budget()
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
    _charge(completion)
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
    """Single-turn multimodal completion; retries transient failures with backoff.

    Retries on APITimeoutError, APIConnectionError, and 5xx/429 APIStatusError
    (up to VL_MAX_RETRIES attempts). 4xx errors (except 429) are not retried —
    they indicate a bad request that won't heal.
    """
    model = model or config.QWEN_VL_MODEL
    last_exc: Exception | None = None
    _check_budget()

    for attempt in range(VL_MAX_RETRIES + 1):
        try:
            completion = client().chat.completions.create(
                model=model,
                messages=_build_vl_messages(prompt, video_url, system=system, fps=fps),
                temperature=0.1,
                timeout=VL_TIMEOUT,
            )
            _charge(completion)
            return completion.choices[0].message.content
        except _RETRYABLE as e:
            last_exc = e
            if attempt < VL_MAX_RETRIES:
                wait = 2 ** attempt
                logger.warning(
                    "VL call attempt %d/%d failed (%s), retrying in %ds: %s",
                    attempt + 1, VL_MAX_RETRIES + 1, type(e).__name__, wait, e,
                )
                time.sleep(wait)
        except APIStatusError as e:
            last_exc = e
            err_msg = str(e)
            # 429 (rate limit), 5xx (server error), and "Failed to download"
            # (OSS blip / propagation delay) are transient and worth retrying.
            retryable = (
                e.status_code == 429
                or e.status_code >= 500
                or (e.status_code == 400 and "Failed to download" in err_msg)
            )
            if retryable:
                if attempt < VL_MAX_RETRIES:
                    wait = 2 ** attempt
                    logger.warning(
                        "VL call attempt %d/%d failed (HTTP %s), retrying in %ds: %s",
                        attempt + 1, VL_MAX_RETRIES + 1, e.status_code, wait, e,
                    )
                    time.sleep(wait)
                    continue
            raise

    raise last_exc  # type: ignore[misc]


def mt_translate(
    text: str,
    *,
    terms: list[dict[str, str]] | None = None,
    source_lang: str = "auto",
    target_lang: str = "Chinese",
    retries: int = 2,
) -> str:
    """Translate one text via Qwen-MT; returns the original text on failure.

    Qwen-MT is a purpose-built translation model on the same DashScope endpoint.
    It takes a single user message (the text to translate) and a term-intervention
    glossary passed through extra_body.translation_options. Returning the original
    text on failure lets the caller leave it uncached and retry later.

    Args:
        text (str): The source text to translate.
        terms (list[dict[str, str]] | None): Glossary of {"source", "target"} pairs
            forcing specific term equivalents.
        source_lang (str): Full English source-language name, or "auto".
        target_lang (str): Full English target-language name.
        retries (int): Extra attempts after the first before giving up.

    Returns:
        str: The translated text, or the original text if every attempt fails.
    """
    options: dict = {"source_lang": source_lang, "target_lang": target_lang}
    if terms:
        options["terms"] = terms
    for attempt in range(retries + 1):
        try:
            completion = client().chat.completions.create(
                model=config.QWEN_MT_MODEL,
                messages=[{"role": "user", "content": text}],
                extra_body={"translation_options": options},
            )
            translated = completion.choices[0].message.content
            return translated if translated else text
        except Exception:
            logger.exception(
                "Qwen-MT call failed (attempt %s/%s, text len=%s)",
                attempt + 1, retries + 1, len(text),
            )
    return text


def embed(texts: list[str], *, model: str | None = None) -> list[list[float]]:
    """Embeddings for retrieval"""
    response = client().embeddings.create(
        model=model or config.QWEN_EMBEDDING_MODEL,
        input=texts,
    )
    return [item.embedding for item in response.data]
