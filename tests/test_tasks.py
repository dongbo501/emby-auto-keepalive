import time
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.emby import EmbyError
from backend.tasks import plan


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
