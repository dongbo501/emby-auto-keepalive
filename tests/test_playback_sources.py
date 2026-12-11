import pytest
from fastapi.testclient import TestClient

from backend import playback_sources
from backend.main import create_app


def sample(name, **changes):
    return {
        "demo_media": True,
        "method": "GET",
        "status": 206,
        "bytes_sent": 64,
        "client": {"client": name, "version": "1.0", "device_id": "private"},
        "headers": {"accept": "*/*", "accept-language": "en", "authorization": "[已脱敏]"},
    } | changes


@pytest.mark.parametrize(
    "changes",
    [
        {"method": "HEAD"},
        {"demo_media": False},
        {"status": 416},
        {"bytes_sent": 0},
        {"client": {}, "headers": {}},
    ],
)
def test_only_identifiable_media_reads(app, admin, changes):
    writes = app.state.db.writes
    playback_sources.observe(app.state.db, sample("Player", **changes))
    assert app.state.db.writes == writes
    assert admin.get("/api/capture/playback-sources").json() == []


def test_playback_source_snapshot_survives_eviction_and_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(playback_sources, "CAPACITY", 2)
    creds = {"username": "tester", "password": "test-local-123456"}
    args = tmp_path / "cfg", tmp_path / "db", tmp_path / "public"
    app = create_app(*args, background=False)
    with TestClient(app, headers={"X-Console-Request": "1"}) as api:
        assert api.post("/api/setup", json=creds).is_success
        db = app.state.db
        playback_sources.observe(db, sample("Player"))
        writes = db.writes
        playback_sources.observe(db, sample("player", headers={"accept-language": "[已脱敏]"}))
        assert db.writes == writes
        (source,) = api.get("/api/capture/playback-sources").json()
        form = {
            "name": "Demo",
            "url": "https://example.test",
            "username": "demo",
            "profile": source["id"],
        }
        result = api.post("/api/servers", json=form)
        assert result.status_code == 201
        saved = result.json()
        assert saved["form"]["client"] == source["client"]
        assert saved["form"]["profile_source"] == "播放采集 · Player 1.0"
        assert not saved["form"]["authorized"]
        assert api.get("/api/profiles").json() == []
        playback_sources.observe(db, sample("Player", headers={"accept-language": "zh-CN"}))
        assert (
            api.get("/api/capture/playback-sources").json()[0]["client"]["headers"][
                "accept-language"
            ]
            == "zh-CN"
        )
        for name in ("Player B", "Player C"):
            playback_sources.observe(db, sample(name))

    with TestClient(create_app(*args, background=False), headers={"X-Console-Request": "1"}) as api:
        assert api.get("/api/capture/playback-sources").status_code == 401
        assert api.post("/api/login", json=creds).is_success
        sources = api.get("/api/capture/playback-sources").json()
        assert [s["name"] for s in sources] == ["Player B 1.0", "Player C 1.0"]
        assert api.post("/api/servers", json=form).status_code == 404
        (row,) = api.get("/api/servers").json()
        assert row["form"]["client"]["headers"]["accept-language"] == "en"
        row["form"]["client"]["headers"]["accept-language"] = "fr"
        edited = api.put("/api/servers/" + row["id"], json=row["form"])
        assert edited.json()["form"]["client"]["headers"]["accept-language"] == "fr"
        assert api.get("/api/capture/playback-sources").json() == sources
