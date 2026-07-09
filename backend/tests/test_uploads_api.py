"""POST /api/uploads — multipart clip → OSS → {video_url}. OSS put faked at ingest._bucket."""

from app import config, ingest


def _fake_oss(monkeypatch):
    class FakeBucket:
        def put_object(self, key, data, headers=None):
            pass

    monkeypatch.setattr(config, "OSS_ENDPOINT", "https://oss-ap-southeast-1.aliyuncs.com")
    monkeypatch.setattr(config, "OSS_BUCKET", "rally-clips")
    monkeypatch.setattr(ingest, "_bucket", lambda: FakeBucket())


def test_upload_returns_video_url(client, monkeypatch):
    _fake_oss(monkeypatch)
    resp = client.post("/api/uploads", files={"file": ("swing.mp4", b"mp4bytes", "video/mp4")})
    assert resp.status_code == 201
    url = resp.json()["video_url"]
    assert url.startswith("https://rally-clips.oss-ap-southeast-1.aliyuncs.com/clips/")
    assert url.endswith(".mp4")


def test_upload_rejects_wrong_type_without_oss(client, monkeypatch):
    def fail():
        raise AssertionError("must not build a bucket for an invalid file")

    monkeypatch.setattr(ingest, "_bucket", fail)
    resp = client.post("/api/uploads", files={"file": ("swing.avi", b"data", "video/avi")})
    assert resp.status_code == 422
