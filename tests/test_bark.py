import httpx
import pytest


@pytest.mark.parametrize(
    "result,state", [("ok", "sent"), ("server", "pending"), ("timeout", "unknown")]
)
async def test_delivery(admin, app, result, state):
    worker = app.state.bark
    assert admin.put("/api/bark", json={"enabled": True, "device_key": "sample-device"}).is_success
    assert "sample-device" not in admin.get("/api/bark").text

    def handler(req):
        assert req.url.path == "/push" and b"sample-device" in req.content
        if result == "timeout":
            raise httpx.ReadTimeout("test")
        return httpx.Response(200 if result == "ok" else 503, json={"code": 200})

    await worker.client.aclose()
    worker.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert admin.post("/api/bark/test").status_code == 202
    await worker.send_due()
    assert admin.get("/api/bark/history").json()[0]["state"] == state
    if state == "pending":
        for i in range(2):
            with app.state.db.transaction() as db:
                db.execute("update deliveries set due=0")
            await worker.send_due()
        assert admin.get("/api/bark/history").json()[0]["state"] == "failed"


def test_outbox_unique(admin, app):
    with app.state.db.transaction() as db:
        for i in range(2):
            app.state.bark.insert(db, "t", "success", "title", "body", "group")
    assert len(admin.get("/api/bark/history").json()) == 1
