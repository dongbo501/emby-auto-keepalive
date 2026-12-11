from fastapi.testclient import TestClient

from backend.capture import listener


def test_capture_to_profile_and_server_snapshots(admin, app):
    source = TestClient(listener(app.state.capture), client=("127.0.0.1", 1))
    source.get(
        "/demo",
        headers={"user-agent": "MyTester/1", "x-theme": "blue", "Authorization": "Bearer blocked"},
    )
    cid = admin.get("/api/capture").json()["items"][0]["id"]
    draft = admin.get("/api/profiles/capture/" + cid).json()
    assert "blocked" not in str(draft)
    body = {**draft, "authorized": True, "name": "Mine", "scope": "实验服"}
    pid = admin.post("/api/profiles", json=body).json()["id"]
    assert admin.post(f"/api/profiles/{pid}/default").is_success
    form = {"name": "Server", "url": "https://example.test", "username": "operator"}
    row = admin.post("/api/servers", json=form).json()
    assert row["form"]["client"]["headers"]["x-theme"] == "blue"
    exp = admin.get(f"/api/profiles/{pid}/export").json()
    assert admin.post("/api/profiles/import", json=exp).is_success
    exp["client"]["headers"]["x-theme"] = "red"
    assert admin.put(f"/api/profiles/{pid}", json=exp).is_success
    assert admin.get("/api/servers").json()[0]["form"]["client"]["headers"]["x-theme"] == "blue"
    exp["client"]["headers"]["x-api-key"] = "blocked"
    assert admin.post("/api/profiles/import", json=exp).status_code == 422
    assert admin.delete(f"/api/profiles/{pid}").is_success
