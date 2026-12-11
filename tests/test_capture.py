from fastapi.testclient import TestClient

from backend.capture import listener


def test_isolated_capture_and_redaction(admin, app):
    c = TestClient(listener(app.state.capture), client=("127.0.0.1", 1024))
    baseline = app.state.db.writes
    for method in ("get", "post"):
        getattr(c, method)(
            "/auth/secret-segment?api_key=test-secret",
            headers={
                "x-my-app-version": "1.2",
                "x-field": "sample",
                "authorization": 'MediaBrowser Client="Mine", Version="3", Token="test-secret"',
                "x-api-key": "test-secret",
                "x-key": "test-secret",
                "x-auth-value": "test-secret",
                "cookie": "test-secret",
                "x-info": "bearer test-secret",
                "referer": "https://site/?password=test-secret",
            },
        )
    c.get("/api/servers")
    assert c.get("/api/servers").json() == {"ok": True}
    data = admin.get("/api/capture?q=Mine&path=auth").json()
    assert data["total"] == 2 and data["items"][0]["query_names"] == ["api_key"]
    assert "test-secret" not in str(data) and "secret-segment" not in str(data)
    assert data["items"][0]["headers"]["x-field"] == "sample"
    assert app.state.db.writes == baseline
    assert TestClient(listener(app.state.capture), client=("8.8.8.8", 2)).get("/").status_code == 403
    assert admin.put("/api/capture/config", json={"capacity": 2, "status": 204}).is_success
    for _ in range(5):
        assert c.get("/").status_code == 204
    assert admin.get("/api/capture").json()["total"] == 2
    assert admin.delete("/api/capture").is_success
    assert admin.get("/api/capture").json()["total"] == 0
