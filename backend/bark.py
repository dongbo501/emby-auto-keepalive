import asyncio
import json
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import Field, field_validator

from .schema import Form, address


class BarkConfig(Form):
    enabled: bool = False
    url: str = "https://api.day.app"
    device_key: str = Field(default="", max_length=512)
    on_success: bool = True
    on_failure: bool = True
    timeout: int = Field(default=8, ge=1, le=60)
    retries: int = Field(default=2, ge=0, le=8)
    interval: int = Field(default=30, ge=1, le=1800)
    group: str = Field(default="Emby", max_length=100)
    _url = field_validator("url")(address)


class Bark:
    def __init__(self, state, transport=None):
        self.state = state
        rows = state.db.rows("SELECT data FROM bark_config")
        self.config = (
            BarkConfig.model_validate_json(state.security.decrypt(rows[0]["data"]))
            if rows
            else BarkConfig()
        )
        self.client = httpx.AsyncClient(transport=transport, trust_env=False)
        self.job = None

    def public(self):
        return self.config.model_dump(exclude={"device_key"}) | {
            "has_key": bool(self.config.device_key)
        }

    def save(self, cfg):
        if not cfg.device_key and cfg.url == self.config.url:
            cfg.device_key = self.config.device_key
        if cfg.enabled and not cfg.device_key:
            raise HTTPException(422, "启用推送需要 Device Key")
        with self.state.db.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO bark_config VALUES(1,?)",
                (self.state.security.encrypt(cfg.model_dump_json()),),
            )
        self.config = cfg

    def record(self, db, row, success):
        cfg = self.config
        server = self.state.servers.row(row["server_id"])
        form = json.loads(server["form"])
        if not (
            (cfg.enabled or form.get("bark_override"))
            and form["notify"]
            and (cfg.on_success if success else cfg.on_failure)
        ):
            return
        task = dict(db.execute("SELECT * FROM tasks WHERE id=?", (row["id"],)).fetchone())
        zone = ZoneInfo(self.state.options.timezone)

        def date(t):
            return datetime.fromtimestamp(t, zone).strftime("%Y-%m-%d %H:%M:%S") if t else "—"

        media = "、".join(dict.fromkeys(i["name"] for i in json.loads(task["media"])))[:800] or "—"
        lines = [
            f"服务器：{form['name']}",
            f"播放媒体：{media}",
            f"目标时长：{task['target'] / 60:g} 分钟",
            f"有效播放：{task['seconds']:.1f} 秒",
            f"开始：{date(task['started'])}",
            f"结束：{date(task['finished'])}",
        ]
        if success:
            from .tasks import plan

            next_due = (
                date(plan(server, form, self.state.options.timezone)[0])
                if form["advance_cycle"]
                else "周期已完成"
            )
            lines.extend([f"下次截止：{next_due}", f"观看状态：{task['watch_result']}"])
        else:
            lines.extend(
                [f"失败阶段：{task['stage']}", f"失败原因：{task['error']}", f"错误码：{task['code']}"]
            )
        mid = self.insert(
            db,
            task["id"],
            "success" if success else "failure",
            "Emby 保号成功" if success else "Emby 保号失败",
            "\n".join(lines),
            form["bark_group"] or cfg.group,
        )
        if form.get("bark_override") and mid:
            server_cfg = self.state.servers.config(server)
            dest = self.state.security.encrypt(json.dumps([server_cfg.bark_url, server_cfg.bark_key]))
            db.execute("UPDATE deliveries SET destination=? WHERE id=?", (dest, mid))

    @staticmethod
    def insert(db, tid, kind, title, body, group):
        cursor = db.execute(
            """INSERT INTO deliveries(task_id,kind,title,body,group_name,due) VALUES(?,?,?,?,?,?)
            ON CONFLICT(task_id,kind) DO NOTHING""",
            (tid, kind, title, body, group, time.time()),
        )
        return cursor.lastrowid if cursor.rowcount else None

    def start(self):
        if self.state.db.rows("SELECT id FROM deliveries WHERE state='sending' LIMIT 1"):
            with self.state.db.transaction() as db:
                db.execute(
                    "UPDATE deliveries SET state='unknown',reason='重启前投递结果未知' WHERE state='sending'"
                )
        self.job = asyncio.create_task(self.loop())

    async def loop(self):
        while True:
            try:
                await self.send_due()
            except Exception as exc:
                logging.error("通知队列错误 %s", type(exc).__name__)
            await asyncio.sleep(2)

    async def send_due(self):
        rows = self.state.db.rows(
            "SELECT * FROM deliveries WHERE state='pending' AND due<=? ORDER BY id LIMIT 1",
            (time.time(),),
        )
        if not rows:
            return
        msg = rows[0]
        attempts = msg["tries"] + 1
        with self.state.db.transaction() as db:
            db.execute(
                "UPDATE deliveries SET state='sending',tries=? WHERE id=?", (attempts, msg["id"])
            )
        cfg = self.config
        state, reason = "sent", ""
        url, device_key = cfg.url, cfg.device_key
        if msg["destination"]:
            url, device_key = json.loads(self.state.security.decrypt(msg["destination"]))
        if not cfg.enabled and not msg["destination"]:
            state, reason = "skipped", "通知已停用"
        else:
            try:
                res = await self.client.post(
                    url + "/push",
                    json={
                        "device_key": device_key,
                        "title": msg["title"],
                        "body": msg["body"],
                        "group": msg["group_name"],
                    },
                    timeout=cfg.timeout,
                )
                if res.status_code == 429 or res.status_code >= 500:
                    state, reason = "pending", f"HTTP {res.status_code}"
                elif not res.is_success or res.json().get("code") != 200:
                    state, reason = "failed", f"Bark 拒绝通知（HTTP {res.status_code}）"
            except (httpx.ConnectTimeout, httpx.ConnectError, httpx.PoolTimeout):
                state, reason = "pending", "连接 Bark 失败"
            except httpx.RequestError:
                state, reason = "unknown", "无法确认送达结果"
            except (ValueError, AttributeError):
                state, reason = "failed", "Bark 响应无效"
        if state == "pending" and attempts > cfg.retries:
            state = "failed"
        with self.state.db.transaction() as db:
            db.execute(
                "UPDATE deliveries SET state=?,reason=?,due=? WHERE id=?",
                (state, reason, time.time() + cfg.interval, msg["id"]),
            )

    async def close(self):
        if self.job:
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
        await self.client.aclose()


def routes(app, protected):
    r = APIRouter(prefix="/api/bark", dependencies=protected)

    @r.get("")
    async def read():
        return app.state.bark.public()

    @r.put("")
    async def save(body: BarkConfig):
        app.state.bark.save(body)
        return app.state.bark.public()

    @r.post("/test", status_code=202)
    async def test():
        worker = app.state.bark
        if not worker.config.enabled:
            raise HTTPException(409, "请先保存并启用 Bark")
        with app.state.db.transaction() as db:
            mid = worker.insert(
                db, None, "test", "Emby 通知测试", "Bark 配置连接测试", worker.config.group
            )
        return {"id": mid}

    @r.get("/history")
    async def history():
        return app.state.db.rows(
            "SELECT id,title,state,tries,reason,due FROM deliveries ORDER BY id DESC LIMIT 100"
        )

    app.include_router(r)
