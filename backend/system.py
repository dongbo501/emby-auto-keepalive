import logging
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psutil
from fastapi import APIRouter

from .options import Options


def apply(state, options):
    state.options = options
    for pragma, value in {
        "cache_size": -options.cache_kib,
        "wal_autocheckpoint": options.wal_pages,
        "busy_timeout": 5000,
    }.items():
        state.db.conn.execute(f"PRAGMA {pragma}={value}")
    logging.getLogger().setLevel(options.log_level)


def metrics(state):
    db = state.db
    wal = Path(str(db.path) + "-wal")
    proc = psutil.Process()
    rss = proc.memory_info().rss
    for child in proc.children():
        try:
            rss += child.memory_info().rss
        except psutil.NoSuchProcess:
            pass
    io = Path("/sys/fs/cgroup/io.stat")
    return {
        "database_bytes": db.path.stat().st_size,
        "wal_bytes": wal.stat().st_size if wal.exists() else 0,
        "write_transactions": db.writes,
        "journal": db.conn.execute("PRAGMA journal_mode").fetchone()[0],
        "rss_bytes": rss,
        "uptime": int(time.time() - proc.create_time()),
        "capture_count": len(state.capture.records),
        "capture_capacity": state.capture.config.capacity,
        "capture_on": state.capture.listening and state.capture.config.enabled,
        "bark_on": state.bark.config.enabled,
        "profile_count": db.rows("SELECT count(*) AS n FROM profiles")[0]["n"],
        "io": io.read_text()[:4096] if io.is_file() else None,
    }


def routes(app, protected):
    r = APIRouter(prefix="/api", dependencies=protected)
    state = app.state

    @r.get("/settings")
    async def read():
        return state.options

    @r.put("/settings")
    async def save(body: Options):
        with state.db.transaction() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES(1,?)", (body.model_dump_json(),))
        apply(state, body)
        return body

    @r.get("/system")
    async def resources():
        return metrics(state)

    @r.get("/overview")
    async def overview():
        servers = [state.servers.public(row) for row in state.db.rows("SELECT * FROM servers")]
        day = (
            datetime.now(ZoneInfo(state.options.timezone))
            .replace(hour=0, minute=0, second=0, microsecond=0)
            .timestamp()
        )
        counts = {
            r["status"]: r["n"]
            for r in state.db.rows(
                "SELECT status,count(*) AS n FROM tasks WHERE finished>=? GROUP BY status", (day,)
            )
        }
        return {
            "servers": len(servers),
            "healthy": sum(r["health"] == "正常" for r in servers),
            "expiring": sum(
                r["form"]["enabled"] and r["cycle"]["days"] <= max(1, r["form"]["early_days"])
                for r in servers
            ),
            "success": counts.get("success", 0),
            "failed": counts.get("failed", 0),
            "system": metrics(state),
            "active": len(state.tasks.jobs),
            "timezone": state.options.timezone,
        }

    @r.get("/watch-log")
    async def watch_log():
        return state.db.rows("SELECT * FROM watch_log ORDER BY id DESC LIMIT 100")

    app.include_router(r)
