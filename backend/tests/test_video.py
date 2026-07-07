"""ingest.check_video_url — scheme/ext/HEAD constraint checks. HEAD faked at ingest._head."""

import pytest

from app import config, ingest


def _head_ok(**over):
    base = {"content-type": "video/mp4", "content-length": str(5 * 1024 * 1024)}
    base.update(over)
    return lambda url: base


def test_good_https_mp4_passes(monkeypatch):
    monkeypatch.setattr(ingest, "_head", _head_ok())
    ingest.check_video_url("https://cdn.example.com/swing.mp4")  # no raise


def test_non_http_scheme_rejected(monkeypatch):
    monkeypatch.setattr(ingest, "_head", _head_ok())
    with pytest.raises(ingest.VideoConstraintError):
        ingest.check_video_url("ftp://cdn.example.com/swing.mp4")


def test_mov_extension_passes(monkeypatch):
    # A .mov clip (case-insensitive, with a presigned query string) is accepted.
    monkeypatch.setattr(ingest, "_head", _head_ok(**{"content-type": "video/quicktime"}))
    ingest.check_video_url("https://rally-clips.oss-cn-hangzhou.aliyuncs.com/demo.MOV?Signature=abc")


def test_unsupported_extension_rejected(monkeypatch):
    monkeypatch.setattr(ingest, "_head", _head_ok())
    with pytest.raises(ingest.VideoConstraintError):
        ingest.check_video_url("https://cdn.example.com/swing.avi")


def test_non_video_content_type_rejected(monkeypatch):
    monkeypatch.setattr(ingest, "_head", _head_ok(**{"content-type": "text/html"}))
    with pytest.raises(ingest.VideoConstraintError):
        ingest.check_video_url("https://cdn.example.com/swing.mp4")


def test_oversize_content_length_rejected(monkeypatch):
    big = str((config.VIDEO_MAX_MB + 1) * 1024 * 1024)
    monkeypatch.setattr(ingest, "_head", _head_ok(**{"content-length": big}))
    with pytest.raises(ingest.VideoConstraintError):
        ingest.check_video_url("https://cdn.example.com/swing.mp4")


def test_missing_headers_warn_allow(monkeypatch):
    monkeypatch.setattr(ingest, "_head", lambda url: {})  # no content-type/length
    ingest.check_video_url("https://cdn.example.com/swing.mp4")  # no raise


def test_head_failure_warn_allows(monkeypatch):
    # Presigned OSS URLs are signed for GET → HEAD 403s. A HEAD failure must NOT
    # reject the clip (the VL call + raw-fallback is the real safety net).
    def boom(url):
        raise OSError("403 SignatureDoesNotMatch")

    monkeypatch.setattr(ingest, "_head", boom)
    ingest.check_video_url("https://cdn.example.com/swing.mp4?Signature=abc")  # no raise


def test_malformed_content_length_warn_allows(monkeypatch):
    # A present-but-non-numeric Content-Length must not crash int() — warn-allow instead.
    monkeypatch.setattr(ingest, "_head", _head_ok(**{"content-length": "not-a-number"}))
    ingest.check_video_url("https://cdn.example.com/swing.mp4")  # no raise


def test_check_upload_rejects_unsupported_ext():
    with pytest.raises(ingest.VideoConstraintError):
        ingest._check_upload(b"data", "swing.avi")


def test_check_upload_rejects_oversize():
    big = b"0" * ((config.VIDEO_MAX_MB + 1) * 1024 * 1024)
    with pytest.raises(ingest.VideoConstraintError):
        ingest._check_upload(big, "swing.mp4")


class _FakeBucket:
    def __init__(self):
        self.puts = {}

    def put_object(self, key, data, headers=None):
        self.puts["key"] = key
        self.puts["headers"] = headers


def test_upload_clip_puts_public_mp4_and_returns_url(monkeypatch):
    bucket = _FakeBucket()
    monkeypatch.setattr(config, "OSS_ENDPOINT", "https://oss-cn-hangzhou.aliyuncs.com")
    monkeypatch.setattr(config, "OSS_BUCKET", "rally-clips")
    monkeypatch.setattr(ingest, "_bucket", lambda: bucket)

    url = ingest.upload_clip(b"\x00\x01mp4bytes", "swing.mp4")
    assert bucket.puts["key"].startswith("clips/") and bucket.puts["key"].endswith(".mp4")
    assert bucket.puts["headers"]["Content-Type"] == "video/mp4"
    assert bucket.puts["headers"]["x-oss-object-acl"] == "public-read"
    assert url == f"https://rally-clips.oss-cn-hangzhou.aliyuncs.com/{bucket.puts['key']}"


def test_upload_clip_preserves_mov_container(monkeypatch):
    # A .mov upload keeps its extension + gets the right Content-Type (not forced to mp4).
    bucket = _FakeBucket()
    monkeypatch.setattr(config, "OSS_ENDPOINT", "https://oss-cn-hangzhou.aliyuncs.com")
    monkeypatch.setattr(config, "OSS_BUCKET", "rally-clips")
    monkeypatch.setattr(ingest, "_bucket", lambda: bucket)

    url = ingest.upload_clip(b"movbytes", "tennis_demo.MOV")
    assert bucket.puts["key"].endswith(".mov")
    assert bucket.puts["headers"]["Content-Type"] == "video/quicktime"
    assert url.endswith(bucket.puts["key"])


def test_upload_clip_rejects_bad_type_before_oss(monkeypatch):
    def fail():
        raise AssertionError("must not build a bucket for an invalid file")

    monkeypatch.setattr(ingest, "_bucket", fail)
    with pytest.raises(ingest.VideoConstraintError):
        ingest.upload_clip(b"data", "swing.avi")