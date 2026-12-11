import time
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.emby import EmbyError
from backend.tasks import cycle_target, plan


def server(admin, **overrides):
    form = {
        "name": "任务服",
        "url": "https://example.test",
        "username": "test",
        "authorized": True,
        "target_minutes": 0.1,
    }
    return admin.post("/api/servers", json=form | overrides).json()["id"]


def test_calendar():
    zone = ZoneInfo("America/New_York")
    start = datetime(2026, 3, 6, 12, tzinfo=zone).timestamp()
    end, run = plan(
        {"anchor": start, "device": "id"},
        {"cycle_days": 3, "early_days": 1, "at": "02:30", "jitter_minutes": 0, "target_minutes": 6},
        str(zone),
    )
    assert datetime.fromtimestamp(end, zone).hour == 12
    assert datetime.fromtimestamp(run, zone).hour == 3


def test_cycle_target_range_is_stable_and_legacy_is_fixed():
    config = {"target_minutes": 42.5}
    row = {"device": "one-server", "anchor": 100.5}
    assert cycle_target(row, config) == 2550
    assert cycle_target(row, config | {"target_max_minutes": 42.5}) == 2550
    config["target_max_minutes"] = 62.5
    targets = [cycle_target(row | {"anchor": n}, config) for n in range(20)]
    assert all(2550 <= target <= 3750 for target in targets)
    assert len(set(targets)) > 1
    assert cycle_target(row, config) == cycle_target(row.copy(), config.copy())


def test_range_snapshot_after_failure_and_edit(admin, app):
    sid = server(admin, target_minutes=35, target_max_minutes=50)
    path = "/api/servers/" + sid
    (row,) = admin.get("/api/servers").json()
    target = row["cycle"]["target_seconds"]
    assert 2100 <= target <= 3000
    assert admin.put(path, json=row["form"] | {"target_max_minutes": 34}).status_code == 422
    first = admin.post(path + "/run").json()["id"]
    app.state.tasks.update(first, status="failed", seconds=10)
    saved = admin.put(
        path, json=row["form"] | {"target_minutes": 1, "target_max_minutes": 2}
    ).json()
    assert saved["cycle"]["target_seconds"] == target
    assert saved["cycle"]["remaining_seconds"] == target - 10
    second = admin.post(path + "/run").json()["id"]
    assert app.state.db.rows("SELECT seconds,target FROM tasks WHERE id=?", (second,)) == [
        {"seconds": 10, "target": target}
    ]


async def test_claim_progress_restart_and_missed_schedule(admin, app):
    sid = server(admin, automatic=True, retries=0)
    st = app.state
    with st.db.transaction() as db:
        db.execute("update servers set anchor=?", (time.time() - 86400 * 40,))

    # Inject a controlled player at the service seam.
    async def fail(row, progress, save):
        progress(2)
        raise EmbyError("读取", "network", "连接中断", True)

    st.play = fail
    await st.tasks.tick()
    import asyncio

    await asyncio.gather(*st.tasks.jobs.values())
    await st.tasks.tick()
    assert st.db.rows("select status,seconds from tasks") == [{"status": "failed", "seconds": 2.0}]
    assert admin.post(f"/api/servers/{sid}/run").is_success
    assert admin.post(f"/api/servers/{sid}/run").status_code == 409
    with st.db.transaction() as db:
        db.execute("update tasks set status='running',attempts=1 where status='queued'")
    st.tasks.start()
    assert len(st.db.rows("select id from tasks where status='failed'")) == 2
    await st.tasks.close()
