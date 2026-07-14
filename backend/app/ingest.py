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
from requests.exceptions import ConnectionError as RequestsConnectionError, SSLError, Timeout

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

def _probe_url(url: str) -> str | None:
    """Check that the video URL is accessible before we send it to the VL model.

    Does a Range GET (first 4 KiB) to verify the URL resolves and returns 2xx.
    Returns None on success, or an error message string on failure.
    """
    try:
        req = urllib.request.Request(url, method="GET")
        req.add_header("Range", "bytes=0-4095")
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 (scheme checked by caller)
            if resp.status >= 400:
                return f"Video URL returned HTTP {resp.status} — the link may be expired or private."
            return None
    except urllib.error.HTTPError as e:
        return (
            f"Video URL returned HTTP {e.code} — the link may be expired or private. "
            "Try uploading the clip instead of pasting a URL."
        )
    except Exception as e:
        # Network error — log but don't block; the VL call may still succeed
        # from DashScope's servers even if we can't reach it from here.
        logger.info("Pre-flight probe of %s failed (%s), proceeding anyway", url[:80], e)
        return None


def extract_video(video_url: str, *, model: str | None = None, fps: float | None = None) -> tuple[list[Observation], str]:
    """Run Qwen-VL extraction on a clip URL; returns (observations, model_used).

    Args:
        video_url: Public URL of the clip.
        model: VL model override (default: config.QWEN_VL_MODEL).
        fps: Frame sampling rate override (default: config.QWEN_VL_FPS).
    """
    # Pre-flight: check the URL is accessible before spending a VL call.
    probe_err = _probe_url(video_url)
    if probe_err:
        raise VideoConstraintError(probe_err)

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

    Checks: scheme, extension, and a best-effort probe to verify the URL is
    reachable. Presigned OSS URLs are signed for GET only and reject HEAD with
    403, so we fall back to a Range GET when HEAD is rejected — a 403 from GET
    means the link is genuinely expired or private.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise VideoConstraintError("Clip URL must be a public http(s) link.")
    if PurePosixPath(parsed.path).suffix.lower() not in config.VIDEO_ALLOWED_EXTS:
        raise VideoConstraintError(
            f"Clip must be one of {', '.join(config.VIDEO_ALLOWED_EXTS)}."
        )

    # Try HEAD first. If rejected (presigned OSS URLs are signed for GET only),
    # fall back to a Range GET. A 403/404 from GET means the link is genuinely
    # dead. Network errors are warn-allowed — the VL call may still succeed from
    # DashScope's servers.
    ctype = None
    clen = None
    try:
        headers = _head(url)
        ctype = headers.get("content-type", "")
        clen = headers.get("content-length")
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            # HEAD rejected — try a Range GET (presigned URLs are signed for GET).
            try:
                req = urllib.request.Request(url, method="GET")
                req.add_header("Range", "bytes=0-4095")
                with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
                    ctype = resp.headers.get("Content-Type", "")
                    clen = resp.headers.get("Content-Length")
            except urllib.error.HTTPError as e2:
                if e2.code in (403, 404):
                    raise VideoConstraintError(
                        f"Video URL returned HTTP {e2.code} — the link may be expired or private. "
                        "Try uploading the clip instead of pasting a URL."
                    )
                return
            except Exception:
                return
        # Other HTTP errors → warn-allow.
    except Exception:
        return  # Network error → warn-allow.

    if ctype and not ctype.startswith("video/"):
        raise VideoConstraintError(f"URL is not a video (Content-Type: {ctype}).")
    if clen:
        try:
            size = int(clen)
        except (TypeError, ValueError):
            size = 0
        if size > config.VIDEO_MAX_MB * 1024 * 1024:
            raise VideoConstraintError(f"Clip is larger than {config.VIDEO_MAX_MB} MB.")


# ── OSS upload ──────────────────────────────────────────────────────────────

def _check_upload(data: bytes, filename: str) -> None:
    """Validate uploaded bytes before spending an OSS put. Raise VideoConstraintError."""
    if PurePosixPath(filename).suffix.lower() not in config.VIDEO_ALLOWED_EXTS:
        raise VideoConstraintError(f"Clip must be one of {', '.join(config.VIDEO_ALLOWED_EXTS)}.")
    if len(data) > config.VIDEO_MAX_MB * 1024 * 1024:
        raise VideoConstraintError(f"Clip is larger than {config.VIDEO_MAX_MB} MB.")


# Transient network faults uploading to OSS: SSL EOF from TLS-intercepting VPNs,
# plus read/write timeouts and dropped connections on a slow or throttled link to
# a China-routed endpoint. All are worth a retry with backoff.
_RETRYABLE_UPLOAD_ERRORS = (SSLError, Timeout, RequestsConnectionError)


class _SSLRetryAdapter(HTTPAdapter):
    """HTTPAdapter that retries transient upload faults with exponential backoff.

    Retries a failed send up to *max_retries* times on any of
    *_RETRYABLE_UPLOAD_ERRORS* (SSL EOF, timeouts, dropped connections — all common
    behind VPNs/proxies or on a slow link), waiting
    *backoff_factor * (2 ** attempt)* seconds between attempts.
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
            except _RETRYABLE_UPLOAD_ERRORS as e:
                last_exc = e
                if attempt < self._ssl_max_retries:
                    wait = self._ssl_backoff * (2 ** attempt)
                    logger.warning(
                        "Upload error on attempt %d/%d for %s, retrying in %.1fs: %s",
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
    # Generous per-request timeout: a large clip over a slow/VPN'd link to a
    # China-routed endpoint can exceed oss2's 60s default mid-write.
    return oss2.Bucket(
        auth, config.OSS_ENDPOINT, config.OSS_BUCKET, session=session,
        connect_timeout=config.OSS_UPLOAD_TIMEOUT,
    )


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