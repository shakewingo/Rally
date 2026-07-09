"""extract_video: VL reply → Observations (parse_observations reused). qwen.vl_chat faked."""

import json

from app import config, ingest, qwen

FAKE_VL = json.dumps(
    [
        {
            "stroke": "forehand",
            "situation": "open stance rally",
            "outcome": "heavy topspin, lands deep",
            "error_pattern": None,
            "confidence": 0.7,
            "source_ref": "00:03-00:09",
        }
    ]
)


def test_extract_video_returns_observations_and_model(monkeypatch):
    monkeypatch.setattr(qwen, "vl_chat", lambda *a, **kw: FAKE_VL)
    obs, model = ingest.extract_video("https://x/clip.mp4")
    assert model == config.QWEN_VL_MODEL
    assert len(obs) == 1
    assert obs[0].stroke == "forehand"
    assert obs[0].source_ref == "00:03-00:09"


def test_extract_video_passes_url_and_fps(monkeypatch):
    seen = {}

    def capture(prompt, video_url, **kw):
        seen["url"] = video_url
        seen["fps"] = kw.get("fps")
        return "[]"

    monkeypatch.setattr(qwen, "vl_chat", capture)
    ingest.extract_video("https://x/clip.mp4")
    assert seen["url"] == "https://x/clip.mp4"
    assert seen["fps"] == config.QWEN_VL_FPS
