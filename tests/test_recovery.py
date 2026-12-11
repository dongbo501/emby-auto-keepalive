import asyncio
import json
import time

from fastapi.testclient import TestClient
from test_tasks import server

from backend.emby import EmbyError
from backend.main import create_app


def test_persistent_setup_and_crypto(tmp_path):
    cfg, data = tmp_path / "config", tmp_path / "data"
    auth = {"username": "a", "password": "long-test-password"}
    for fresh in (True, False):
        app = create_app(cfg, data, tmp_path / "public", background=False)
        with TestClient(app, headers={"X-Console-Request": "1"}) as c:
            if fresh:
                assert c.post("/api/setup", json=auth).is_success
                sid = server(c, authentication="token", token="secret-test-key", user_id="u")
            else:
                assert c.get("/api/servers").status_code == 401
                assert c.post("/api/login", json=auth).is_success
                assert c.get("/api/servers").json()[0]["id"] == sid
                assert app.state.servers.config(app.state.servers.row(sid)).token == "secret-test-key"


async def test_independent_bark_and_cycle_resume(admin, app):
    sid = server(admin, advance_cycle=False, bark_override=True, bark_key="fake-override")
    cfg = app.state.servers.row(sid)
    assert "fake-override" not in str(cfg)

    async def once(row, credit, save):
        credit(row["target"])
        row["watch_result"] = "preserve"

    app.state.play = once
    admin.post("api/servers/" + sid + "/run")
    await app.state.tasks.tick()
    await asyncio.gather(*app.state.tasks.jobs.values())
    deliveries = app.state.db.rows("SELECT task_id,destination FROM deliveries")
    assert len(deliveries) == 1 and "fake-override" not in str(deliveries)
    assert json.loads(app.state.security.decrypt(deliveries[0]["destination"]))[1] == "fake-override"
    assert admin.post(f"/api/servers/{sid}/run").status_code == 409
    form = admin.get("/api/servers").json()[0]["form"]
    updated = admin.put(f"/api/servers/{sid}", json=form | {"advance_cycle": True}).json()
    assert updated["anchor"] > cfg["anchor"] and updated["cycle"]["next"]


async def test_durable_retry_and_partial_credit(admin, app):
    sid = server(admin, retries=1)
    tid = admin.post(f"/api/servers/{sid}/run").json()["id"]

    async def broken(row, credit, save):
        credit(2)
        raise EmbyError("读取", "net", "连接中断", True)

    st = app.state
    st.play = broken
    await st.tasks.tick()
    await asyncio.gather(*st.tasks.jobs.values())
    row = admin.get("/api/tasks").json()[0]
    assert row["status"] == "retry" and row["wake"] > time.time() and row["attempts"] == 1
    st.tasks.update(tid, wake=0)
    await st.tasks.tick()
    await asyncio.gather(*st.tasks.jobs.values())
    assert admin.get("/api/tasks").json()[0]["status"] == "failed"
    manual = admin.post(f"/api/servers/{sid}/run").json()["id"]
    assert st.db.rows("SELECT seconds FROM tasks WHERE id=?", (manual,))[0]["seconds"] == 2


def test_unauthenticated_management(client):
    for path in ("servers", "tasks", "profiles", "capture", "bark", "system", "overview", "settings"):
        assert client.get("/api/" + path).status_code == 401
