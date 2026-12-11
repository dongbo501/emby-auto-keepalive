import asyncio
import json
import logging
import math
import random
import time
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import APIRouter, HTTPException

from .db import pack
from .emby import EmbyError

LIVE = ("queued", "running", "retry")


def cycle_target(row, form):
    low = form["target_minutes"] * 60
    upper = form.get("target_max_minutes")
    if upper is None or upper == form["target_minutes"]:
        return low
    high = upper * 60
    rng = random.Random(f"duration/{row['device']}/{row['anchor']}")
    whole_seconds = range(math.ceil(low), math.floor(high) + 1)
    return rng.choice(whole_seconds) if whole_seconds else rng.uniform(low, high)


def plan(row, form, timezone, target=None):
    zone = ZoneInfo(timezone)
    start = datetime.fromtimestamp(row["anchor"], zone)
    deadline = start + timedelta(days=form["cycle_days"])
    day = deadline.date() - timedelta(days=form["early_days"])
    when = datetime.combine(day, datetime.strptime(form["at"], "%H:%M").time(), zone).timestamp()
    jitter = random.Random(f"{row['device']}/{row['anchor']}").randint(0, form["jitter_minutes"] * 60)
    if target is None:
        target = cycle_target(row, form)
    return deadline.timestamp(), max(
        row["anchor"], min(when + jitter, deadline.timestamp() - target)
    )


class Tasks:
    def __init__(self, state):
        self.state = state
        self.jobs = {}
        self.progress = {}
        self.scheduler = AsyncIOScheduler()
        self.stopping = False
        self.checked_at = 0.0

    def active(self, sid):
        return self.state.db.rows(
            "SELECT id FROM tasks WHERE server_id=? AND status IN ('queued','running','retry')", (sid,)
        )

    def cycle(self, row):
        config = json.loads(row["form"])
        last = self.state.db.rows(
            "SELECT id,status,seconds,target FROM tasks WHERE server_id=? AND anchor=? ORDER BY created DESC LIMIT 1",
            (row["id"], row["anchor"]),
        )
        target = last[0]["target"] if last else cycle_target(row, config)
        deadline, when = plan(row, config, self.state.options.timezone, target)
        now = time.time()
        status = (
            "已过期"
            if now >= deadline
            else "等待执行"
            if now >= when
            else "即将到期"
            if deadline - now <= max(1, config["early_days"]) * 86400
            else "正常"
        )
        seconds = 0
        if last:
            task = last[0]
            seconds = self.progress.get(task["id"], task["seconds"])
            status = {
                "queued": "等待执行",
                "running": "正在执行",
                "retry": "等待重试",
                "success": "已完成",
                "failed": "执行失败",
            }.get(task["status"], status)
        return {
            "deadline": deadline,
            "next": when if not last else None,
            "status": status,
            "seconds": seconds,
            "target_seconds": target,
            "remaining_seconds": max(0, target - seconds),
            "days": round((deadline - now) / 86400, 1),
        }

    def enqueue(self, sid):
        row = self.state.servers.row(sid)
        config = json.loads(row["form"])
        if not config["enabled"] or not config["authorized"]:
            raise HTTPException(409, "请先启用服务器并确认自动化许可")
        if self.active(sid):
            raise HTTPException(409, "该服务器已有活动任务")
        if (
            row["completed"] is not None
            and row["completed"] >= row["anchor"]
            and not config["advance_cycle"]
        ):
            raise HTTPException(409, "当前周期已完成，请开启自动进入下一周期")
        # Carry verified media time and unfinished stop/cleanup work across manual retries.
        previous = self.state.db.rows(
            "SELECT target,seconds,media FROM tasks WHERE server_id=? AND anchor=? AND status='failed' ORDER BY created DESC LIMIT 1",
            (sid, row["anchor"]),
        )
        target = previous[0]["target"] if previous else cycle_target(row, config)
        credit = min(previous[0]["seconds"], target) if previous else 0
        media = previous[0]["media"] if previous else "[]"
        task_id = uuid.uuid4().hex
        with self.state.db.transaction() as db:
            db.execute(
                "INSERT INTO tasks(id,server_id,anchor,status,target,created,wake,seconds,media) VALUES(?,?,?,'queued',?,?,?,?,?)",
                (
                    task_id,
                    sid,
                    row["anchor"],
                    target,
                    time.time(),
                    time.time(),
                    credit,
                    media,
                ),
            )
        return {"id": task_id}

    def start(self):
        for row in self.state.db.rows("SELECT * FROM tasks WHERE status='running'"):
            self.fail(
                row, EmbyError("重启恢复", "interrupted", "上次进程中断，仅保留已持久化进度", True)
            )
        self.scheduler.add_job(self.tick, "interval", seconds=2, max_instances=1, coalesce=True)
        self.scheduler.add_job(self.prune, "interval", hours=12)
        self.scheduler.start()

    def prune(self):
        cutoff = time.time() - self.state.options.retention_days * 86400
        for table, col in (("tasks", "finished"), ("watch_log", "at"), ("deliveries", "due")):
            where = col + "<?"
            if table == "tasks":
                where += " AND anchor!=(SELECT anchor FROM servers WHERE servers.id=tasks.server_id)"
            if table == "deliveries":
                where += " AND state NOT IN ('pending','sending')"
            if self.state.db.rows(f"SELECT id FROM {table} WHERE {where} LIMIT 1", (cutoff,)):
                with self.state.db.transaction() as db:
                    db.execute(f"DELETE FROM {table} WHERE {where}", (cutoff,))

    async def tick(self):
        if self.stopping:
            return
        now = time.time()
        if now >= self.checked_at:
            self.checked_at = now + 30
            for row in self.state.db.rows(
                "SELECT * FROM servers WHERE json_extract(form,'$.automatic')=1"
            ):
                cfg = json.loads(row["form"])
                if cfg["enabled"] and cfg["authorized"]:
                    cycle = self.cycle(row)
                    if cycle["next"] is not None and cycle["next"] <= now:
                        self.enqueue(row["id"])
        capacity = self.state.options.concurrency - len(self.jobs)
        if capacity <= 0:
            return
        for row in self.state.db.rows(
            "SELECT * FROM tasks WHERE status IN ('queued','retry') AND wake<=? ORDER BY wake LIMIT ?",
            (time.time(), capacity),
        ):
            if row["id"] in self.jobs:
                continue
            self.jobs[row["id"]] = asyncio.create_task(self.execute(row))

    def update(self, tid, **fields):
        with self.state.db.transaction() as db:
            db.execute(
                "UPDATE tasks SET " + ",".join(k + "=?" for k in fields) + " WHERE id=?",
                (*fields.values(), tid),
            )

    def log_media(self, row):
        self.update(row["id"], media=pack(row["items"]), stage=row["stage"], seconds=row["seconds"])

    def complete(self, row):
        now = time.time()
        config = self.state.servers.config(self.state.servers.row(row["server_id"]))
        with self.state.db.transaction() as db:
            db.execute(
                "UPDATE tasks SET status='success',stage='已完成',seconds=?,finished=?,watch_result=?,code='',error='' WHERE id=?",
                (row["seconds"], now, row["watch_result"], row["id"]),
            )
            db.execute(
                "UPDATE servers SET completed=?,anchor=CASE WHEN ? THEN ? ELSE anchor END,health='正常' WHERE id=?",
                (now, config.advance_cycle, now, row["server_id"]),
            )
            self.event(db, row, True)
        logging.info("播放完成 %s", row["id"])

    def fail(self, row, exc):
        cfg = self.state.servers.config(self.state.servers.row(row["server_id"]))
        retry = exc.retryable and row["attempts"] <= cfg.retries
        now = time.time()
        with self.state.db.transaction() as db:
            db.execute(
                "UPDATE tasks SET status=?,stage=?,code=?,error=?,seconds=?,wake=?,finished=? WHERE id=?",
                (
                    "retry" if retry else "failed",
                    exc.stage,
                    exc.code,
                    exc.message,
                    row["seconds"],
                    now + min(900, 30 * 2 ** min(row["attempts"], 6)),
                    None if retry else now,
                    row["id"],
                ),
            )
            if not retry:
                self.event(db, row, False)
        logging.warning("任务 %s 阶段 %s 错误 %s", row["id"], exc.stage, exc.code)

    def event(self, db, row, success):
        if hasattr(self.state, "bark"):
            self.state.bark.record(db, row, success)

    async def execute(self, row):
        tid = row["id"]
        row["attempts"] += 1
        row["items"] = json.loads(row["media"])
        self.update(
            tid,
            status="running",
            started=row["started"] or time.time(),
            attempts=row["attempts"],
            stage="连接",
        )
        saved_at = time.monotonic()

        def progress(seconds):
            nonlocal saved_at
            row["seconds"] = seconds
            self.progress[tid] = seconds
            if time.monotonic() - saved_at >= self.state.options.flush_seconds:
                self.update(tid, seconds=seconds, media=pack(row["items"]))
                saved_at = time.monotonic()

        try:
            logging.info("开始播放任务 %s", tid)
            await self.state.play(row, progress, self.log_media)
            if row["seconds"] + 0.001 < row["target"]:
                raise EmbyError("有效时长", "short", "实际读取时长不足", True)
            self.complete(row)
        except EmbyError as exc:
            self.fail(row, exc)
        except asyncio.CancelledError:
            self.fail(row, EmbyError("关机", "shutdown", "已保存播放进度", True))
            raise
        except Exception as exc:
            self.fail(row, EmbyError("任务执行", type(exc).__name__, "执行过程中发生异常", True))
        finally:
            self.jobs.pop(tid, None)
            self.progress.pop(tid, None)

    async def close(self):
        self.stopping = True
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        jobs = list(self.jobs.values())
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


def routes(app, protected):
    r = APIRouter(prefix="/api", dependencies=protected)

    @r.post("/servers/{sid}/run", status_code=202)
    async def run(sid: str):
        return app.state.tasks.enqueue(sid)

    @r.get("/tasks")
    async def history(status: str = "", limit: int = 100, offset: int = 0):
        rows = app.state.db.rows(
            """SELECT t.*, json_extract(s.form,'$.name') AS server_name FROM tasks t
          JOIN servers s ON s.id=t.server_id WHERE (?='' OR t.status=?) ORDER BY t.created DESC LIMIT ? OFFSET ?""",
            (status, status, min(max(limit, 1), 200), max(offset, 0)),
        )
        for row in rows:
            row["media"] = json.loads(row["media"])
            row["seconds"] = app.state.tasks.progress.get(row["id"], row["seconds"])
        return rows

    @r.delete("/tasks/history")
    async def clear():
        with app.state.db.transaction() as db:
            # Keep the current cycle marker; clearing history must not schedule failed/completed work again.
            count = db.execute("""DELETE FROM tasks WHERE status IN ('success','failed') AND
              anchor != (SELECT anchor FROM servers WHERE servers.id=tasks.server_id)""").rowcount
        return {"removed": count}

    app.include_router(r)
