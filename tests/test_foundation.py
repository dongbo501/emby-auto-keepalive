def test_first_run_and_restart(app, client):
    credentials = {"username": "operator", "password": "correct-horse-123"}
    assert client.get("/api/session").json() == {"initialized": False, "authenticated": False}
    assert client.post("/api/setup", json=credentials).is_success
    assert client.post("/api/setup", json=credentials).status_code == 409
    assert client.post("/api/logout").is_success
    assert client.post("/api/login", json=credentials).is_success
    assert client.get("/api/session").json()["authenticated"]


def test_headers_required(client):
    assert client.post("/api/setup", json={}, headers={"X-Console-Request": ""}).status_code == 403
