import json
import logging
import sqlite3
import time
from collections import deque
from ipaddress import ip_address, ip_network
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field, field_validator

from . import playback_sources
from .demo import Demo
from .headers import capture_values, identity, safe_path
from .schema import Form


class CaptureConfig(Form):
    enabled: bool = True
    networks: list[str] = Field(
        default_factory=lambda: [
            "127.0.0.0/8",
            "::1/128",
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
            "fc00::/7",
        ],
        min_length=1,
        max_length=32,
    )
    status: int = Field(default=200, ge=200, le=599)
    response: dict = Field(default_factory=lambda: {"ok": True})
    capacity: int = Field(default=1000, ge=1, le=2000)

    @field_validator("networks")
    @classmethod
    def valid_networks(cls, values):
        return [str(ip_network(v, strict=False)) for v in values]

    @field_validator("response")
    @classmethod
    def bounded(cls, value):
        if len(json.dumps(value)) > 8192:
            raise ValueError("响应 JSON 上限为 8 KB")
        return value


class Collector:
    def __init__(self, config=None):
        self.records = deque()
        self.db = None
        self.demo = Demo()
        self.ready = True
        self.configure(config or CaptureConfig())
        self.listening = False

    def configure(self, cfg):
        self.config = cfg
        self.networks = [ip_network(net) for net in cfg.networks]
        self.records = deque(self.records, maxlen=cfg.capacity)

    def authorize(self, request):
        if not self.ready or not self.config.enabled:
            raise HTTPException(503, "采集已停用")
        host = request.client.host if request.client else ""
        try:
            allowed = any(ip_address(host) in net for net in self.networks)
        except ValueError:
            allowed = False
        if not allowed:
            raise HTTPException(403, "来源不在可信网络内")

    def snapshot(self, request):
        host = request.client.host if request.client else ""
        pairs = list(request.headers.items())
        return {
            "id": uuid4().hex,
            "at": time.time(),
            "method": request.method,
            "path": safe_path(request.url.path),
            "source": host,
            "query_names": list(dict.fromkeys(k[:100] for k in request.query_params.keys()))[:64],
            "headers": capture_values(pairs),
            "client": identity(pairs),
            "status": 0,
            "bytes_sent": 0,
            "complete": False,
        }

    def ordinary_response(self, request):
        if self.config.status in (204, 205, 304) or request.method == "HEAD":
            return Response(status_code=self.config.status)
        return JSONResponse(self.config.response, self.config.status)

    def search(self, q="", path="", since=0, until=0):
        q = q.casefold()
        return [
            r
            for r in self.records
            if since <= r["at"]
            and (not until or r["at"] <= until)
            and path.casefold() in r["path"].casefold()
            and (
                not q
                or q in " ".join([r["headers"].get("user-agent", ""), *r["client"].values()]).casefold()
            )
        ]


class CaptureTraffic:
    def __init__(self, app, collector):
        self.app, self.collector = app, collector

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/.well-known/keepalive-health":
            return await self.app(scope, receive, send)
        request = Request(scope)
        try:
            self.collector.authorize(request)
        except HTTPException as exc:
            return await JSONResponse({"detail": exc.detail}, exc.status_code)(scope, receive, send)
        started = time.perf_counter()
        record = self.collector.snapshot(request)

        async def measured(message):
            if message["type"] == "http.response.start":
                record["status"] = message["status"]
                record["duration_ms"] = round((time.perf_counter() - started) * 1000, 3)
                state = scope.get("state") or {}
                if state.get("demo_run"):
                    record.update(demo_run=state["demo_run"], demo_media=bool(state.get("demo_media")))
                self.collector.records.appendleft(record)
                message = dict(
                    message,
                    headers=[
                        *message["headers"],
                        (b"x-content-type-options", b"nosniff"),
                        (b"cache-control", b"no-store"),
                        (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
                    ],
                )
            await send(message)
            if message["type"] == "http.response.body":
                first_body = record["bytes_sent"] == 0
                record["bytes_sent"] += len(message.get("body", b""))
                record["complete"] = not message.get("more_body", False)
                if (
                    first_body
                    and record["bytes_sent"]
                    and record.get("demo_media")
                    and self.collector.db
                ):
                    try:
                        playback_sources.observe(self.collector.db, record)
                    except sqlite3.Error:
                        logging.getLogger(__name__).exception("保存播放采集来源失败")

        return await self.app(scope, receive, measured)


def listener(collector):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app):
        collector.listening = True
        try:
            yield
        finally:
            collector.listening = False

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    app.add_middleware(CaptureTraffic, collector=collector)

    @app.get("/.well-known/keepalive-health")
    async def health():
        return {"ok": True}

    @app.api_route(
        "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"]
    )
    async def record(request: Request, path: str):
        response = await collector.demo.dispatch(request)
        return response if response is not None else collector.ordinary_response(request)

    return app


def routes(app, protected):
    r = APIRouter(prefix="/api/capture", dependencies=protected)

    @r.get("")
    async def list_records(
        q: str = "",
        path: str = "",
        since: float = 0,
        until: float = 0,
        limit: int = 100,
        offset: int = 0,
    ):
        rows = app.state.capture.search(q, path, since, until)
        return {
            "total": len(rows),
            "items": rows[max(0, offset) : max(0, offset) + max(1, min(limit, 2000))],
        }

    @r.delete("")
    async def clear():
        app.state.capture.records.clear()
        return {"ok": True}

    @r.get("/config")
    async def config():
        return app.state.capture.config

    @r.get("/playback-sources")
    async def sources():
        return playback_sources.options(app.state.db)

    @r.put("/config")
    async def configure(body: CaptureConfig):
        with app.state.db.transaction() as db:
            db.execute("INSERT OR REPLACE INTO capture_settings VALUES(1,?)", (body.model_dump_json(),))
        app.state.capture.configure(body)
        return body

    @r.get("/demo")
    async def demo_status():
        return app.state.capture.demo.credentials()

    @r.post("/demo/start")
    async def demo_start():
        if not app.state.capture.config.enabled:
            raise HTTPException(409, "请先启用采集监听")
        try:
            return app.state.capture.demo.start()
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from None

    @r.post("/demo/stop")
    async def demo_stop():
        return app.state.capture.demo.stop()

    app.include_router(r)
