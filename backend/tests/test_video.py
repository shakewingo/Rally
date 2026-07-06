"""video.check_video_url — scheme/ext/HEAD constraint checks. HEAD faked at video._head."""

import pytest

from app import config, video


def _head_ok(**over):
    base = {"content-type": "video/mp4", "content-length": str(5 * 1024 * 1024)}
    base.update(over)
    return lambda url: base


def test_good_https_mp4_passes(monkeypatch):
    monkeypatch.setattr(video, "_head", _head_ok())
    video.check_video_url("https://cdn.example.com/swing.mp4")  # no raise


def test_non_http_scheme_rejected(monkeypatch):
    monkeypatch.setattr(video, "_head", _head_ok())
    with pytest.raises(video.VideoConstraintError):
        video.check_video_url("ftp://cdn.example.com/swing.mp4")


def test_mov_extension_passes(monkeypatch):
    # A .mov clip (case-insensitive, with a presigned query string) is accepted.
    monkeypatch.setattr(video, "_head", _head_ok(**{"content-type": "video/quicktime"}))
    video.check_video_url("https://rally-clips.oss-cn-hangzhou.aliyuncs.com/demo.MOV?Signature=abc")


def test_unsupported_extension_rejected(monkeypatch):
    monkeypatch.setattr(video, "_head", _head_ok())
    with pytest.raises(video.VideoConstraintError):
        video.check_video_url("https://cdn.example.com/swing.avi")


def test_non_video_content_type_rejected(monkeypatch):
    monkeypatch.setattr(video, "_head", _head_ok(**{"content-type": "text/html"}))
    with pytest.raises(video.VideoConstraintError):
        video.check_video_url("https://cdn.example.com/swing.mp4")


def test_oversize_content_length_rejected(monkeypatch):
    big = str((config.VIDEO_MAX_MB + 1) * 1024 * 1024)
    monkeypatch.setattr(video, "_head", _head_ok(**{"content-length": big}))
    with pytest.raises(video.VideoConstraintError):
        video.check_video_url("https://cdn.example.com/swing.mp4")


def test_missing_headers_warn_allow(monkeypatch):
    monkeypatch.setattr(video, "_head", lambda url: {})  # no content-type/length
    video.check_video_url("https://cdn.example.com/swing.mp4")  # no raise


def test_head_failure_warn_allows(monkeypatch):
    # Presigned OSS URLs are signed for GET → HEAD 403s. A HEAD failure must NOT
    # reject the clip (the VL call + raw-fallback is the real safety net).
    def boom(url):
        raise OSError("403 SignatureDoesNotMatch")

    monkeypatch.setattr(video, "_head", boom)
    video.check_video_url("https://cdn.example.com/swing.mp4?Signature=abc")  # no raise
