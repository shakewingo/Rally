"""Video-specific concerns: URL pre-flight constraint checks and OSS upload.

Keeps ingest.py focused on extraction and sessions.py free of HTTP/OSS. The VL
model call itself lives in qwen.vl_chat; this module never imports the model.
"""

import urllib.request
import uuid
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
    if clen:
        try:
            size = int(clen)
        except (TypeError, ValueError):
            size = 0  # malformed header → warn-allow, let the VL call decide
        if size > config.VIDEO_MAX_MB * 1024 * 1024:
            raise VideoConstraintError(f"Clip is larger than {config.VIDEO_MAX_MB} MB.")


def check_upload(data: bytes, filename: str) -> None:
    """Validate uploaded bytes before spending an OSS put. Raise VideoConstraintError."""
    if PurePosixPath(filename).suffix.lower() not in config.VIDEO_ALLOWED_EXTS:
        raise VideoConstraintError(f"Clip must be one of {', '.join(config.VIDEO_ALLOWED_EXTS)}.")
    if len(data) > config.VIDEO_MAX_MB * 1024 * 1024:
        raise VideoConstraintError(f"Clip is larger than {config.VIDEO_MAX_MB} MB.")


def _bucket():
    """Build an oss2 Bucket from config. Raise RuntimeError if OSS isn't configured. Mocked in tests."""
    import oss2

    if not all(
        (config.OSS_ENDPOINT, config.OSS_BUCKET, config.OSS_ACCESS_KEY_ID, config.OSS_ACCESS_KEY_SECRET)
    ):
        raise RuntimeError("OSS is not configured (set OSS_ENDPOINT/BUCKET/ACCESS_KEY_ID/ACCESS_KEY_SECRET).")
    auth = oss2.Auth(config.OSS_ACCESS_KEY_ID, config.OSS_ACCESS_KEY_SECRET)
    return oss2.Bucket(auth, config.OSS_ENDPOINT, config.OSS_BUCKET)


def upload_clip(data: bytes, filename: str) -> str:
    """Put the clip to OSS (public-read) and return its stable public URL.

    The original container is preserved (a .mov stays a .mov) so both browser
    playback and the VL fetch get the right Content-Type.
    """
    check_upload(data, filename)
    ext = PurePosixPath(filename).suffix.lower()
    key = f"clips/{uuid.uuid4().hex}{ext}"
    content_type = config.VIDEO_CONTENT_TYPES.get(ext, "application/octet-stream")
    _bucket().put_object(
        key, data, headers={"Content-Type": content_type, "x-oss-object-acl": "public-read"}
    )
    host = config.OSS_ENDPOINT.split("://", 1)[-1]  # strip scheme
    return f"https://{config.OSS_BUCKET}.{host}/{key}"
