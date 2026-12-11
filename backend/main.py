import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import bark, capture, playback, profiles, servers, system, tasks
from .db import Database
from .emby import EmbyError
from .options import Options
from .security import Security


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


def create_app(
    config=Path("/config"), data=Path("/data"), public=Path("public"), background=True, collector=None
):
    @asynccontextmanager
    async def lifespan(app):
        state = app.state
        state.db = Database(data)
        try:
            state.security = Security(config)
            state.servers = servers.Servers(state)
            state.capture = collector or capture.Collector()
            state.capture.db = state.db
            saved = state.db.rows("SELECT data FROM capture_settings")
            if saved:
                state.capture.configure(capture.CaptureConfig.model_validate_json(saved[0]["data"]))
            saved = state.db.rows("SELECT body FROM settings")
            system.apply(state, Options.model_validate_json(saved[0]["body"]) if saved else Options())
            state.tasks = tasks.Tasks(state)
            state.play = playback.Playback(state)
            state.bark = bark.Bark(state)
            if background:
                state.bark.start()
                state.tasks.start()
            state.capture.ready = True
            try:
                yield
            finally:
                state.capture.ready = False
                state.capture.db = None
                await state.tasks.close()
                await state.bark.close()
        finally:
            state.db.close()

    app = FastAPI(
        title="Emby Auto KeepAlive", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if (
                request.headers.get("X-Console-Request") != "1"
                or request.headers.get("sec-fetch-site") == "cross-site"
            ):
                return JSONResponse({"detail": "需要同源管理请求"}, 403)
        response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc):
        return JSONResponse(
            {
                "detail": "；".join(
                    f"{'.'.join(map(str, e['loc'][1:]))} {e['msg']}" for e in exc.errors()
                )
            },
            422,
        )

    def require(request: Request):
        app.state.security.require(request)

    protected = [Depends(require)]

    @app.get("/healthz")
    async def health():
        return {"ok": True}

    @app.get("/api/session")
    async def session(request: Request):
        ready = bool(app.state.db.rows("SELECT id FROM admin"))
        authenticated = (
            app.state.security.sessions.get(request.cookies.get("console_sid"), 0) > time.monotonic()
        )
        return {"initialized": ready, "authenticated": authenticated}

    def signed_in(request, response):
        response.set_cookie(
            "console_sid",
            app.state.security.session(),
            max_age=43200,
            path="/api",
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
        return {"authenticated": True}

    @app.post("/api/setup")
    async def setup(body: Credentials, request: Request, response: Response):
        with app.state.db.transaction() as conn:
            if conn.execute("SELECT 1 FROM admin").fetchone():
                raise HTTPException(409, "管理员已初始化")
            if len(body.password) < 12:
                raise HTTPException(422, "管理员密码至少 12 个字符")
            conn.execute(
                "INSERT INTO admin VALUES(1,?,?)",
                (body.username, app.state.security.digest(body.password)),
            )
        return signed_in(request, response)

    @app.post("/api/login")
    async def login(body: Credentials, request: Request, response: Response):
        sec = app.state.security
        ip = request.client.host if request.client else "local"
        count, until = sec.errors.get(ip, (0, 0))
        now = time.monotonic()
        if now >= until:
            count, until = 0, now + 300
        if count >= 8:
            raise HTTPException(429, "请稍后再试")
        rows = app.state.db.rows("SELECT name,hash FROM admin")
        if (
            not rows
            or not sec.verify(body.password, rows[0]["hash"])
            or body.username != rows[0]["name"]
        ):
            sec.errors[ip] = (count + 1, until)
            if len(sec.errors) > 2048:
                sec.errors.popitem(last=False)
            raise HTTPException(401, "账号或密码不正确")
        sec.errors.pop(ip, None)
        return signed_in(request, response)

    @app.post("/api/logout", dependencies=protected)
    async def logout(request: Request, response: Response):
        app.state.security.sessions.pop(request.cookies.get("console_sid"), None)
        response.delete_cookie("console_sid", path="/api")
        return {"ok": True}

    @app.exception_handler(EmbyError)
    async def remote_error(request, exc):
        return JSONResponse({"detail": f"{exc.stage} · {exc.message}", "code": exc.code}, 502)

    system.routes(app, protected)
    profiles.routes(app, protected)
    capture.routes(app, protected)
    bark.routes(app, protected)
    playback.routes(app, protected)
    servers.routes(app, protected)
    tasks.routes(app, protected)
    if public.is_dir():
        app.mount("/", StaticFiles(directory=public, html=True), name="web")
    return app
