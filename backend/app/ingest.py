"""Ingestion: Qwen structured extraction of Observations from a session note or video clip.

The extraction contract (PLAN.md §4.1): the model returns a JSON array of
observations grounded in the note/clip, with source_ref quoting verbatim.
Parsing is deliberately separate from the model call so it can be tested
without the network.

Video-specific concerns (URL pre-flight, OSS upload) live here too, keeping
sessions.py and main.py free of HTTP/OSS details. The VL model call itself
goes through qwen.vl_chat — this module never imports the model directly.
"""

import json
import logging
import re
import time
import urllib.request
import uuid
from pathlib import PurePosixPath
from urllib.parse import urlparse

from pydantic import ValidationError
from requests.adapters import HTTPAdapter
from requests.exceptions import SSLError

from . import config, qwen
from .models import STROKES, Observation

logger = logging.getLogger(__name__)


class IngestError(Exception):
    """Raised when the model output cannot be parsed into observations."""


class VideoConstraintError(Exception):
    """A clip URL/file fails a hard pre-flight constraint (bad scheme, wrong type, too big)."""


# ── Observation parsing ────────────────────────────────────────────────────

def parse_observations(raw: str) -> list[Observation]:
    """Parse model output into Observations; raise IngestError on anything else."""
    text = raw.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise IngestError(f"model output is not JSON: {e}") from e
    if isinstance(data, dict) and isinstance(data.get("observations"), list):
        data = data["observations"]
    if not isinstance(data, list):
        raise IngestError("model output is not a JSON array of observations")
    try:
        return [Observation.model_validate(item) for item in data]
    except ValidationError as e:
        raise IngestError(f"observation failed validation: {e}") from e


# ── Text extraction ─────────────────────────────────────────────────────────

def extract(note: str) -> tuple[list[Observation], str]:
    """Run Qwen extraction on a note; returns (observations, model_used)."""
    model = config.QWEN_CHAT_MODEL
    reply = qwen.chat(
        qwen.render_prompt("extraction_user.jinja", note=note),
        system=qwen.render_prompt("extraction_system.jinja", strokes=list(STROKES)),
        model=model,
    )
    return parse_observations(reply), model


# ── Video extraction ────────────────────────────────────────────────────────

def extract_video(video_url: str, *, model: str | None = None, fps: float | None = None) -> tuple[list[Observation], str]:
    """Run Qwen-VL extraction on a clip URL; returns (observations, model_used).

    Args:
        video_url: Public URL of the clip.
        model: VL model override (default: config.QWEN_VL_MODEL).
        fps: Frame sampling rate override (default: config.QWEN_VL_FPS).
    """
    model = model or config.QWEN_VL_MODEL
    fps = fps or config.QWEN_VL_FPS
    reply = qwen.vl_chat(
        qwen.render_prompt("video_extraction_user.jinja"),
        video_url,
        system=qwen.render_prompt("video_extraction_system.jinja", strokes=list(STROKES)),
        model=model,
        fps=fps,
    )
    return parse_observations(reply), model


# ── Video URL pre-flight ────────────────────────────────────────────────────

def _head(url: str) -> dict[str, str]:
    """Response headers for a HEAD request, keys lowercased. Mocked in tests."""
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 (scheme checked by caller)
        return {k.lower(): v for k, v in resp.headers.items()}


def check_video_url(url: str) -> None:
    """Pre-flight a clip URL. Raise VideoConstraintError on a hard failure.

    Hard-checks the cheap local things: scheme (http/https) and a supported
    extension (VIDEO_ALLOWED_EXTS; the query string of a presigned URL is
    ignored). Then best-effort a single HEAD to catch an obvious non-video or
    oversize object — but a HEAD *failure* is warn-allowed, because presigned
    OSS URLs are signed for GET and reject HEAD (403). Duration/resolution can't
    be read from a link; the VL API enforces those, and raw-fallback catches a
    bad clip. So the HEAD is a courtesy, never the gatekeeper.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise VideoConstraintError("Clip URL must be a public http(s) link.")
    if PurePosixPath(parsed.path).suffix.lower() not in config.VIDEO_ALLOWED_EXTS:
        raise VideoConstraintError(
            f"Clip must be one of {', '.join(config.VIDEO_ALLOWED_EXTS)}."
        )
    try:
        headers = _head(url)
    except Exception:
        return  # HEAD unsupported/blocked (e.g. GET-presigned URL) → let the VL call decide
    ctype = headers.get("content-type", "")
    if ctype and not ctype.startswith("video/"):
        raise VideoConstraintError(f"URL is not a video (Content-Type: {ctype}).")
    clen = headers.get("content-length")
    if clen:
        try:
            size = int(clen)
        except (TypeError, ValueError):
            size = 0  # malformed header → warn-allow, let the VL call decide
        if size > config.VIDEO_MAX_MB * 1024 * 1024:
            raise VideoConstraintError(f"Clip is larger than {config.VIDEO_MAX_MB} MB.")


# ── OSS upload ──────────────────────────────────────────────────────────────

def _check_upload(data: bytes, filename: str) -> None:
    """Validate uploaded bytes before spending an OSS put. Raise VideoConstraintError."""
    if PurePosixPath(filename).suffix.lower() not in config.VIDEO_ALLOWED_EXTS:
        raise VideoConstraintError(f"Clip must be one of {', '.join(config.VIDEO_ALLOWED_EXTS)}.")
    if len(data) > config.VIDEO_MAX_MB * 1024 * 1024:
        raise VideoConstraintError(f"Clip is larger than {config.VIDEO_MAX_MB} MB.")


class _SSLRetryAdapter(HTTPAdapter):
    """HTTPAdapter that retries on SSL errors with exponential backoff.

    Transient SSL EOF errors are common behind VPNs or proxies that intercept
    TLS handshakes. This adapter retries a failed send up to *max_retries* times,
    waiting *backoff_factor * (2 ** attempt)* seconds between attempts.
    """

    def __init__(self, max_retries: int = 3, backoff_factor: float = 1.0, **kwargs):
        self._ssl_max_retries = max_retries
        self._ssl_backoff = backoff_factor
        super().__init__(**kwargs)

    def send(self, request, **kwargs):
        last_exc = None
        for attempt in range(self._ssl_max_retries + 1):
            try:
                return super().send(request, **kwargs)
            except SSLError as e:
                last_exc = e
                if attempt < self._ssl_max_retries:
                    wait = self._ssl_backoff * (2 ** attempt)
                    logger.warning(
                        "SSL error on attempt %d/%d for %s, retrying in %.1fs: %s",
                        attempt + 1, self._ssl_max_retries + 1, request.url, wait, e,
                    )
                    time.sleep(wait)
        raise last_exc  # type: ignore[misc]


def _bucket():
    """Build an oss2 Bucket from config. Raise RuntimeError if OSS isn't configured. Mocked in tests."""
    import oss2

    if not all(
        (config.OSS_ENDPOINT, config.OSS_BUCKET, config.OSS_ACCESS_KEY_ID, config.OSS_ACCESS_KEY_SECRET)
    ):
        raise RuntimeError("OSS is not configured (set OSS_ENDPOINT/BUCKET/ACCESS_KEY_ID/ACCESS_KEY_SECRET).")
    auth = oss2.Auth(config.OSS_ACCESS_KEY_ID, config.OSS_ACCESS_KEY_SECRET)
    session = oss2.Session(adapter=_SSLRetryAdapter(max_retries=3, backoff_factor=1.0))
    return oss2.Bucket(auth, config.OSS_ENDPOINT, config.OSS_BUCKET, session=session)


def upload_clip(data: bytes, filename: str) -> str:
    """Put the clip to OSS (public-read) and return its stable public URL.

    The original container is preserved (a .mov stays a .mov) so both browser
    playback and the VL fetch get the right Content-Type.
    """
    _check_upload(data, filename)
    ext = PurePosixPath(filename).suffix.lower()
    key = f"clips/{uuid.uuid4().hex}{ext}"
    content_type = config.VIDEO_CONTENT_TYPES.get(ext, "application/octet-stream")
    _bucket().put_object(
        key, data, headers={"Content-Type": content_type, "x-oss-object-acl": "public-read"}
    )
    host = config.OSS_ENDPOINT.split("://", 1)[-1]  # strip scheme
    return f"https://{config.OSS_BUCKET}.{host}/{key}"