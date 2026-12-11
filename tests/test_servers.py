import httpx


def test_crud_diagnostics_and_isolation(admin, app):
    form = {
        "name": "台北",
        "url": "https://emby.example/emby",
        "username": "a",
        "password": "unique-password",
    }
    row = admin.post("/api/servers", json=form).json()

    def reply(req):
        if req.url.path.endswith("AuthenticateByName"):
            return httpx.Response(200, json={"User": {"Id": "u"}, "AccessToken": "temporary"})
        if req.url.path.endswith("/u"):
            return httpx.Response(200, json={"Id": "u", "Name": "a"})
        return httpx.Response(200, json={"Version": "1", "Items": [], "TotalRecordCount": 7})

    app.state.emby_transport = httpx.MockTransport(reply)
    path = "/api/servers/" + row["id"]
    assert admin.post(path + "/check").json()["info"]["count"] == 7
    other = admin.post(path + "/copy").json()
    assert other["id"] != row["id"]
    assert admin.put(path, json={**row["form"], "target_minutes": 12}).is_success
    assert "unique-password" not in str(app.state.db.rows("select * from servers"))
    assert other["form"]["target_minutes"] == 60
    for code, health in [(401, "认证失败"), (503, "连接失败")]:
        app.state.emby_transport = httpx.MockTransport(lambda req: httpx.Response(code))
        result = admin.post(path + "/check").json()
        assert result["health"] == health and result["anchor"] == row["anchor"]
    assert admin.delete(path).is_success
    assert len(admin.get("/api/servers").json()) == 1
