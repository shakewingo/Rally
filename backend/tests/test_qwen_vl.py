"""Unit tests for the VL message builder — pure, no network."""

from app.qwen import _build_vl_messages


def test_build_vl_messages_has_video_part_and_fps():
    msgs = _build_vl_messages("describe the swing", "https://x/clip.mp4", system="you watch tennis", fps=2.0)
    assert msgs[0] == {"role": "system", "content": "you watch tennis"}
    parts = msgs[1]["content"]
    video = next(p for p in parts if p["type"] == "video_url")
    assert video["video_url"]["url"] == "https://x/clip.mp4"
    assert video["fps"] == 2.0
    assert any(p["type"] == "text" and p["text"] == "describe the swing" for p in parts)


def test_build_vl_messages_without_system_omits_system_role():
    msgs = _build_vl_messages("p", "https://x/clip.mp4", fps=1.0)
    assert all(m["role"] != "system" for m in msgs)
    assert msgs[0]["role"] == "user"
