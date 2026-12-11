import json
import logging
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from json import dumps as pack

from fastapi import APIRouter, HTTPException

from .emby import Emby, EmbyError
from .schema import Server


class Servers:
    def __init__(self, state):
        self.state = state

    def row(self, sid):
        rows = self.state.db.rows("SELECT * FROM servers WHERE id=?", (sid,))
        if not rows:
            raise HTTPException(404, "服务器不存在")
        return rows[0]

    def config(self, row):
        return self._config(row["form"], row["secret"]).model_copy(deep=True)

    @lru_cache(maxsize=128)
    def _config(self, form, encrypted):
        secret = json.loads(self.state.security.decrypt(encrypted))
        return Server.model_validate(json.loads(form) | secret)

    def public(self, row):
        form = json.loads(row["form"])
        return {
            "cycle": self.state.tasks.cycle(row),
            "id": row["id"],
            "form": form,
            "health": row["health"] if form["enabled"] else "已停用",
            "info": json.loads(row["info"]),
            "anchor": row["anchor"],
            "completed": row["completed"],
        }

    def save(self, form, sid=None, *, snapshot=False):
        old = self.row(sid) if sid else None
        if old and self.state.tasks.active(sid):
            raise HTTPException(409, "该服务器有活动任务")
        sid = sid or uuid.uuid4().hex
        from .profiles import resolve

        if not snapshot and not (
            old and form.client and json.loads(old["form"]).get("profile") == form.profile
        ):
            resolve(self.state.db, form)
        values = form.model_dump()
        secrets = {k: values.pop(k) for k in ("password", "token", "bark_key")}
        if old:
            prior = self.config(old)
            if prior.bark_url == form.bark_url and not secrets["bark_key"]:
                secrets["bark_key"] = prior.bark_key
            if prior.url == form.url and prior.authentication == form.authentication:
                for k in ("password", "token"):
                    if not secrets[k]:
                        secrets[k] = getattr(prior, k)
        if form.authentication == "token" and not (form.user_id and secrets["token"]):
            raise HTTPException(422, "Token 认证需要用户 ID 和 Token")
        if form.authentication == "password" and not form.username:
            raise HTTPException(422, "请输入 Emby 用户名")
        if form.bark_override and form.notify and not secrets["bark_key"]:
            raise HTTPException(422, "服务器专属通知需要 Device Key")
        secrets["token" if form.authentication == "password" else "password"] = ""
        with self.state.db.transaction() as db:
            db.execute(
                """INSERT INTO servers(id,form,secret,device,anchor) VALUES(?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET form=excluded.form,secret=excluded.secret""",
                (
                    sid,
                    pack(values),
                    self.state.security.encrypt(pack(secrets)),
                    uuid.uuid4().hex,
                    datetime.now(UTC).timestamp(),
                ),
            )
            if old and (
                prior.url != form.url
                or prior.username != form.username
                or prior.user_id != form.user_id
                or prior.authentication != form.authentication
            ):
                db.execute(
                    "UPDATE servers SET info='{}',health='未检测',anchor=?,completed=NULL WHERE id=?",
                    (datetime.now(UTC).timestamp(), sid),
                )
            elif (
                old
                and form.advance_cycle
                and not prior.advance_cycle
                and old["completed"]
                and old["completed"] >= old["anchor"]
            ):
                db.execute("UPDATE servers SET anchor=? WHERE id=?", (old["completed"], sid))
        logging.info("保存服务器配置 %s", sid)
        self.state.tasks.checked_at = 0
        return self.public(self.row(sid))


def routes(app, protected):
    router = APIRouter(prefix="/api/servers", dependencies=protected)
    state = app.state

    @router.get("")
    async def index():
        return [state.servers.public(r) for r in state.db.rows("SELECT * FROM servers ORDER BY rowid")]

    @router.post("", status_code=201)
    async def create(body: Server):
        return state.servers.save(body)

    @router.put("/{sid}")
    async def update(sid: str, body: Server):
        return state.servers.save(body, sid)

    @router.post("/{sid}/copy", status_code=201)
    async def duplicate(sid: str):
        form = state.servers.config(state.servers.row(sid))
        return state.servers.save(
            form.model_copy(update={"name": form.name[:96] + " 副本", "automatic": False}),
            snapshot=True,
        )

    @router.delete("/{sid}")
    async def delete(sid: str):
        state.servers.row(sid)
        if state.tasks.active(sid):
            raise HTTPException(409, "该服务器有活动任务")
        with state.db.transaction() as db:
            db.execute("DELETE FROM servers WHERE id=?", (sid,))
        return {"ok": True}

    @router.post("/{sid}/check")
    async def check(sid: str):
        row = state.servers.row(sid)
        config = state.servers.config(row)
        if not config.enabled:
            raise HTTPException(409, "服务器已停用")
        try:
            async with Emby(config, row["device"], getattr(state, "emby_transport", None)) as emby:
                info = await emby.inspect()
            status = "正常"
        except EmbyError as exc:
            status = "认证失败" if exc.stage == "认证" or exc.code in {"401", "403"} else "连接失败"
            info = {"error": exc.message, "stage": exc.stage, "code": exc.code}
        with state.db.transaction() as db:
            db.execute(
                "UPDATE servers SET health=?,info=? WHERE id=? AND form=? AND secret=?",
                (status, pack(info), sid, row["form"], row["secret"]),
            )
        return state.servers.public(state.servers.row(sid))

    app.include_router(router)
