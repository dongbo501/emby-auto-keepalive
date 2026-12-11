import json

from fastapi.testclient import TestClient

from backend.capture import listener


def test_login_browse_play_capture_and_stop(admin, app, tmp_path):
    collector = app.state.capture
    collector.demo.directory = tmp_path
    sample = b"abcdefgh" * 1024
    (tmp_path / "demo.mp4").write_bytes(sample)
    (tmp_path / "poster.jpg").write_bytes(b"jpeg")
    creds = admin.post("/api/capture/demo/start").json()
    assert admin.post("/api/capture/demo/start").json() == creds
    appclient = TestClient(listener(collector), client=("127.0.0.1", 23))
    assert appclient.get("/emby/System/Info/Public").json()["ServerName"] == "KeepAlive 演示"
    assert appclient.get("/emby/Items").status_code == 401
    assert (
        appclient.post(
            "/emby/Users/AuthenticateByName", json={"Username": "demo", "Pw": "wrong-test-password"}
        ).status_code
        == 401
    )
    login = appclient.post(
        "/emby/Users/AuthenticateByName", json={"Username": "demo", "Pw": creds["password"]}
    )
    assert login.is_success
    auth = login.json()
    uid = auth["User"]["Id"]
    token = auth["AccessToken"]
    assert auth["SessionInfo"]["UserId"] == uid
    appclient.headers["X-Emby-Authorization"] = (
        f'MediaBrowser Client="Test", Version="1", Token="{token}"'
    )
    lib = appclient.get(f"/emby/Users/{uid}/Views").json()["Items"][0]
    movie = appclient.get(f"/emby/Users/{uid}/Items", params={"ParentId": lib["Id"]}).json()["Items"][0]
    meta = appclient.post("/emby/Items/" + movie["Id"] + "/PlaybackInfo", json={}).json()
    assert meta["PlaySessionId"] and meta["MediaSources"][0]["SupportsDirectPlay"]
    appclient.headers.pop("X-Emby-Authorization")
    url = meta["MediaSources"][0]["DirectStreamUrl"]
    sources_url = "/api/capture/playback-sources"
    appclient.headers.update(
        {
            "User-Agent": "ExamplePlayer/1.2 (Platform)",
            "Accept": "video/*",
            "X-Private-Preference": "local",
        }
    )
    assert appclient.head(url).headers["content-length"] == str(len(sample))
    assert admin.get(sources_url).json() == []
    partial = appclient.get(url, headers={"Range": "bytes=3-7", "Accept-Language": "zh-CN"})
    assert partial.status_code == 206 and partial.content == sample[3:8]
    writes = app.state.db.writes
    assert appclient.get(url).content == sample
    invalid = appclient.get(url, headers={"Range": "bytes=90000-"})
    assert invalid.status_code == 416
    assert app.state.db.writes == writes
    (source,) = admin.get(sources_url).json()
    assert source["name"] == "ExamplePlayer 1.2"
    assert source["client"]["headers"] == {"accept": "video/*", "accept-language": "zh-CN"}
    assert source["client"]["user_agent"] == "EmbyAutoKeepAlive/1.0"
    assert source["client"]["device_id"] == ""
    appclient.headers["X-Emby-Token"] = token
    assert appclient.post("/emby/Sessions/Playing", json={"ItemId": movie["Id"]}).status_code == 204
    assert appclient.post("/emby/Sessions/Playing/Stopped", json={}).status_code == 204
    rows = admin.get("/api/capture").json()["items"]
    dump = json.dumps(rows)
    for secret in (token, creds["password"], "wrong-test-password"):
        assert secret not in dump
    served = next(r for r in rows if r.get("demo_media") and r["status"] == 206)
    assert (
        served["bytes_sent"] == 5 and served["complete"] and served["headers"]["range"] == "bytes=3-7"
    )
    assert appclient.get("/ordinary").json() == {"ok": True}
    assert admin.post("/api/capture/demo/stop").json() == {"active": False}
    assert appclient.get(url).json() == {"ok": True}
    new = admin.post("/api/capture/demo/start").json()
    assert new["run_id"] != creds["run_id"]
    assert appclient.get(url).status_code == 401


def test_demo_respects_listener_access_and_body_limit(admin, app, tmp_path):
    app.state.capture.demo.directory = tmp_path
    (tmp_path / "demo.mp4").write_bytes(b"fixture")
    admin.post("/api/capture/demo/start")
    listener_app = listener(app.state.capture)
    outside = TestClient(listener_app, client=("8.8.8.8", 9))
    assert outside.get("/emby/System/Info/Public").status_code == 403
    inside = TestClient(listener_app, client=("127.0.0.1", 9))
    assert inside.post("/emby/Users/AuthenticateByName", content=b"a" * 8193).status_code == 413
    assert len(app.state.capture.records) == 1
