import json
import time
from uuid import uuid4

from fastapi import APIRouter, HTTPException

from . import playback_sources
from .profile_model import ClientHeaders, Profile, allowed


def record(db, pid):
    rows = db.rows("SELECT * FROM profiles WHERE id=?", (pid,))
    if not rows:
        raise HTTPException(404, "配置档不存在")
    return rows[0]


def public(row):
    return {
        "id": row["id"],
        "created": row["created"],
        "updated": row["updated"],
        "default": bool(row["is_default"]),
        **json.loads(row["data"]),
    }


def resolve(db, server):
    selected = server.profile
    if selected == "default":
        rows = db.rows("SELECT * FROM profiles WHERE is_default=1")
        profile = public(rows[0]) if rows else None
    elif selected in {"project", "none", "own", "authorized"}:
        profile = None
    elif selected.startswith("playback-"):
        profile = playback_sources.get(db, selected)
    else:
        profile = public(record(db, selected))
    if not server.client:
        server.client = ClientHeaders.model_validate(profile["client"]) if profile else ClientHeaders()
    if selected == "none":
        server.client = ClientHeaders()
    if profile:
        server.profile_source = profile["source"]
    if selected in {"own", "authorized"} and not server.profile_source.strip():
        raise HTTPException(422, "请填写自有或授权客户端配置来源")
    return server


def routes(app, protected):
    r = APIRouter(prefix="/api/profiles", dependencies=protected)

    def save(body, pid=None):
        db = app.state.db
        if pid:
            record(db, pid)
        pid = pid or uuid4().hex
        now = time.time()
        with db.transaction() as conn:
            conn.execute(
                """INSERT INTO profiles(id,data,created,updated) VALUES(?,?,?,?)
              ON CONFLICT(id) DO UPDATE SET data=excluded.data,updated=excluded.updated""",
                (pid, body.model_dump_json(), now, now),
            )
        return public(record(db, pid))

    @r.get("")
    async def index():
        return [
            public(row) for row in app.state.db.rows("SELECT * FROM profiles ORDER BY updated DESC")
        ]

    @r.post("", status_code=201)
    async def create(body: Profile):
        return save(body)

    @r.post("/import", status_code=201)
    async def import_profile(body: Profile):
        return save(body)

    @r.get("/{pid}/export")
    async def export(pid: str):
        return json.loads(record(app.state.db, pid)["data"])

    @r.get("/capture/{cid}")
    async def candidate(cid: str):
        item = next((r for r in app.state.capture.records if r["id"] == cid), None)
        if item is None:
            raise HTTPException(404, "采集记录已过期")
        safe = {k: v for k, v in item["headers"].items() if allowed(k, v)}
        fields = {k: v for k, v in item["client"].items() if k in ClientHeaders.model_fields}
        fields["user_agent"] = item["headers"].get("user-agent", "EmbyAutoKeepAlive/1.0")
        # Only validated non-secret fields may leave capture as a profile draft.
        clean = {}
        for k, v in fields.items():
            try:
                ClientHeaders.model_validate({k: v})
            except ValueError:
                continue
            clean[k] = v
        return {
            "source": "授权测试采集 " + item["id"],
            "client": ClientHeaders(**clean, headers=dict(list(safe.items())[:32])),
        }

    @r.put("/{pid}")
    async def edit(pid: str, body: Profile):
        return save(body, pid)

    @r.post("/{pid}/copy", status_code=201)
    async def copy(pid: str):
        body = Profile.model_validate_json(record(app.state.db, pid)["data"])
        body.name = body.name[:96] + " 副本"
        return save(body)

    @r.post("/{pid}/default")
    async def set_default(pid: str):
        db = app.state.db
        record(db, pid)
        with db.transaction() as conn:
            conn.execute("UPDATE profiles SET is_default=0 WHERE is_default=1")
            conn.execute("UPDATE profiles SET is_default=1 WHERE id=?", (pid,))
        return {"ok": True}

    @r.delete("/{pid}")
    async def delete(pid: str):
        db = app.state.db
        record(db, pid)
        with db.transaction() as conn:
            conn.execute("DELETE FROM profiles WHERE id=?", (pid,))
        return {"ok": True}

    app.include_router(r)
