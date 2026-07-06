"""Video-specific concerns: URL pre-flight constraint checks and OSS upload.

Keeps ingest.py focused on extraction and sessions.py free of HTTP/OSS. The VL
model call itself lives in qwen.vl_chat; this module never imports the model.
"""

import urllib.request
from pathlib import PurePosixPath
from urllib.parse import urlparse

from . import config


class VideoConstraintError(Exception):
    """A clip URL/file fails a hard pre-flight constraint (bad scheme, wrong type, too big)."""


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
    if clen and int(clen) > config.VIDEO_MAX_MB * 1024 * 1024:
        raise VideoConstraintError(f"Clip is larger than {config.VIDEO_MAX_MB} MB.")
