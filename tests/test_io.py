import asyncio

from test_tasks import server


async def test_batched_progress_and_persisted_settings(admin, app):
    sid = server(admin)
    assert admin.post(f"/api/servers/{sid}/run").is_success
    state = app.state
    start = state.db.writes

    async def play(row, progress, journal):
        for i in range(1, 601):
            progress(i / 100)
        row["watch_result"] = "保留"

    state.play = play
    await state.tasks.tick()
    await asyncio.gather(*state.tasks.jobs.values())
    assert state.db.writes - start == 2
    assert state.db.rows("select seconds,status from tasks") == [{"seconds": 6, "status": "success"}]
    assert admin.get("/api/system").json()["journal"] == "wal"
    assert admin.put(
        "/api/settings", json={"timezone": "Asia/Shanghai", "flush_seconds": 90}
    ).is_success
    assert "Asia/Shanghai" in state.db.rows("SELECT body FROM settings")[0]["body"]


async def test_one_hour_checkpoint_cadence(admin, app, monkeypatch):
    """Advance the task's clock without delaying the test runner."""
    import time
    from types import SimpleNamespace

    from backend import tasks

    sid = server(admin, target_minutes=60)
    assert admin.post(f"/api/servers/{sid}/run").is_success
    elapsed = 0
    monkeypatch.setattr(tasks, "time", SimpleNamespace(time=time.time, monotonic=lambda: elapsed))
    state = app.state
    baseline = state.db.writes

    async def stream(row, credit, journal):
        nonlocal elapsed
        for elapsed in range(1, 3601):
            credit(elapsed)
            if elapsed in (59, 60, 3599):
                saved = state.db.rows("SELECT seconds FROM tasks WHERE id=?", (row["id"],))[0]
                assert saved["seconds"] == (elapsed // 60) * 60
        row["watch_result"] = "保留"

    state.play = stream
    await state.tasks.tick()
    await asyncio.gather(*state.tasks.jobs.values())
    assert state.db.writes - baseline == 62  # start, 60 checkpoints, final
