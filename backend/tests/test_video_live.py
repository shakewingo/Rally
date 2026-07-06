"""Live Qwen-VL: a real public mp4 → status transitions cleanly. Opt-in (-m live).

Set RALLY_TEST_CLIP_URL to a public tennis .mp4 for a meaningful observation check;
otherwise the test is skipped.
"""

import os

import pytest


@pytest.mark.live
def test_live_video_extraction(client):
    url = os.getenv("RALLY_TEST_CLIP_URL")
    if not url:
        pytest.skip("set RALLY_TEST_CLIP_URL to a public tennis .mp4 to run this")
    resp = client.post("/api/sessions", json={"video_url": url})
    assert resp.status_code == 201
    body = resp.json()
    assert body["source"] == "video"
    assert body["status"] in ("ingested", "failed")  # never crashes; raw-fallback if VL rejects
    if body["status"] == "ingested":
        assert isinstance(body["observations"], list)
