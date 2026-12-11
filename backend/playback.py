import asyncio
import random
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, Request

from .emby import Emby, EmbyError, key

TICKS = 10_000_000


def media_url(client, path):
    base = urlsplit(client.config.url)
    parsed = urlsplit(path)
    if not parsed.netloc and not parsed.scheme:
        # Emby may return /Videos/... relative to the configured API prefix.
        if not (base.path and parsed.path.startswith(base.path.rstrip("/") + "/")):
            path = path.lstrip("/")
        parsed = urlsplit(urljoin(client.config.url + "/", path))
    if (
        parsed.scheme not in ("http", "https")
        or parsed.username
        or parsed.password
        or parsed.netloc != base.netloc
        or parsed.scheme != base.scheme
    ):
        raise EmbyError("媒体源", "origin", "服务器返回了不同来源的媒体地址")
    query = dict(parse_qsl(parsed.query))
    query["api_key"] = client.http.headers["X-Emby-Token"]
    return urlunsplit(parsed._replace(query=urlencode(query)))


def device_profile(config):
    profile = {
        "Name": "KeepAlive FFmpeg",
        "DirectPlayProfiles": [{"Type": "Video", "Container": "mp4,mkv,mov,ts,m4v,webm,avi"}],
        "TranscodingProfiles": [
            {
                "Type": "Video",
                "Container": "ts",
                "Protocol": "hls",
                "Context": "Streaming",
                "VideoCodec": "h264",
                "AudioCodec": "aac",
                "MaxAudioChannels": "2",
            }
        ],
    }
    if config.bitrate is not None:
        profile.update(MaxStreamingBitrate=config.bitrate, MaxStaticBitrate=config.bitrate)
    if config.height is not None:
        profile["CodecProfiles"] = [
            {
                "Type": "Video",
                "Conditions": [
                    {
                        "Condition": "LessThanEqual",
                        "Property": "Height",
                        "Value": str(config.height),
                        "IsRequired": True,
                    }
                ],
            }
        ]
    return profile


async def negotiate(client, item):
    cfg = client.config
    reply = await client.call(
        "播放协商",
        "POST",
        f"Items/{item}/PlaybackInfo",
        json={
            "UserId": client.user,
            "DeviceProfile": device_profile(cfg),
            **({"MaxStreamingBitrate": cfg.bitrate} if cfg.bitrate is not None else {}),
            "IsPlayback": True,
            "EnableDirectPlay": cfg.quality in ("direct", "auto"),
            "EnableDirectStream": cfg.quality in ("remux", "auto"),
            "EnableTranscoding": cfg.quality in ("transcode", "auto"),
        },
    )
    session = key(reply.get("PlaySessionId"))
    for src in reply.get("MediaSources", []):
        if not src.get("Id") or src.get("RequiresOpening"):
            continue
        source = key(src["Id"])
        direct = f"Videos/{item}/stream?" + urlencode(
            {"Static": "true", "MediaSourceId": source, "PlaySessionId": session}
        )
        height = max(
            (s.get("Height") or 0 for s in src.get("MediaStreams", []) if s.get("Type") == "Video"),
            default=0,
        )
        bitrate = src.get("Bitrate") or 0
        fits = (cfg.bitrate is None or 0 < bitrate <= cfg.bitrate) and (
            cfg.height is None or 0 < height <= cfg.height
        )
        choices = [
            ("direct", "DirectPlay", fits and src.get("SupportsDirectPlay"), direct),
            (
                "remux",
                "DirectStream",
                fits and src.get("SupportsDirectStream"),
                src.get("DirectStreamUrl") or direct,
            ),
            ("transcode", "Transcode", src.get("SupportsTranscoding"), src.get("TranscodingUrl")),
        ]
        for mode, method, enabled, url in choices:
            if cfg.quality in ("auto", mode) and enabled and url:
                return {
                    "ItemId": item,
                    "MediaSourceId": source,
                    "PlaySessionId": session,
                    "PlayMethod": method,
                }, media_url(client, url)
    raise EmbyError("播放协商", "unplayable", "没有符合画质和码率要求的媒体源")


async def candidates(client, remaining, used, recent):
    cfg = client.config
    found = {}
    for library in cfg.libraries or [None]:
        if len(found) >= 500:
            break
        params = {
            "Recursive": "true",
            "IncludeItemTypes": ",".join(cfg.types),
            "EnableImages": "false",
            "Limit": 100,
            "SortBy": "Random" if cfg.randomize else "SortName",
        }
        if library:
            params["ParentId"] = library
        for page in range(3):
            data = await client.call(
                "媒体列表",
                "GET",
                f"Users/{client.user}/Items",
                params=params | {"StartIndex": 100 * page},
            )
            items = data.get("Items", [])
            for item in items:
                duration = int(item.get("RunTimeTicks") or 0) / TICKS
                if (
                    item.get("Id") not in used
                    and duration >= max(1, cfg.min_minutes * 60)
                    and not item.get("IsFolder")
                ):
                    found[key(item.get("Id"))] = (duration, str(item.get("Name", "未命名"))[:200])
            if len(items) < 100 or len(found) >= 500:
                break
    ids = list(found)
    if cfg.randomize:
        random.SystemRandom().shuffle(ids)
    ids.sort(key=lambda i: (i in recent, found[i][0] < remaining))
    return [(i, *found[i]) for i in ids]


async def read_stream(url, limit, progress, agent, stall, headers=None):
    """Count advancing demuxed media timestamps at at most real-time speed."""
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-nostats",
        "-stats_period",
        "0.5",
        "-progress",
        "pipe:1",
        "-protocol_whitelist",
        "http,https,tls,tcp,crypto",
        "-rw_timeout",
        str(stall * 1000000),
    ]
    if urlsplit(url).scheme == "https":
        args.extend(["-tls_verify", "1", "-ca_file", "/etc/ssl/certs/ca-certificates.crt"])
    args.extend(["-user_agent", agent])
    if headers:
        args += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
    args += ["-re", "-i", url, "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-f", "null", "-"]
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    valid = 0.0
    prior = None
    last = time.monotonic()
    try:
        while valid < limit:
            try:
                line = await asyncio.wait_for(
                    proc.stdout.readline(), max(0.01, stall - (time.monotonic() - last))
                )
            except TimeoutError:
                raise EmbyError("读取媒体流", "stalled", "媒体流停止推进", True) from None
            if not line:
                if await proc.wait() != 0 or valid < 0.01:
                    raise EmbyError("读取媒体流", "stream_error", "FFmpeg 未能读取完整媒体流", True)
                break
            if not line.startswith(b"out_time_us="):
                continue
            try:
                pts = int(line.partition(b"=")[2]) / 1_000_000
            except ValueError:
                continue
            if prior is None or pts > prior:
                now = time.monotonic()
                if prior is not None:
                    valid = min(limit, valid + min(pts - prior, now - last))
                    progress(valid)
                prior, last = pts, now
        return valid
    finally:
        if proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), 3)
            except ProcessLookupError:
                pass
            except TimeoutError:
                proc.kill()
                await proc.wait()


async def watch_data(client, item, action="preserve"):
    path = f"Users/{client.user}/Items/{key(item)}"

    async def read():
        data = (await client.call("读取观看状态", "GET", path)).get("UserData")
        if not isinstance(data, dict):
            raise EmbyError("观看状态", "missing", "服务器未返回观看状态")
        return data

    before = await read()
    if action == "preserve":
        return before
    if action == "unplayed":
        await client.call("标记未观看", "DELETE", f"Users/{client.user}/PlayedItems/{item}")
    data = await read()
    if data.get("PlaybackPositionTicks", 0):
        await client.call(
            "重置进度", "POST", path + "/UserData", json=data | {"PlaybackPositionTicks": 0}
        )
    after = await read()
    if after.get("PlaybackPositionTicks") != 0 or (
        action == "unplayed" and after.get("Played") is not False
    ):
        raise EmbyError("验证观看状态", "unconfirmed", "服务器未确认观看状态变更", True)
    return after


class Playback:
    def __init__(self, state):
        self.state = state

    async def stop(self, client, item):
        if not item["closed"]:
            await client.call(
                "结束会话",
                "POST",
                "Sessions/Playing/Stopped",
                json=item["session"] | {"PositionTicks": int(item["seconds"] * TICKS)},
            )
            if item["session"]["PlayMethod"] == "Transcode":
                await client.call(
                    "结束转码",
                    "DELETE",
                    "Videos/ActiveEncodings",
                    params={
                        "DeviceId": client.device,
                        "PlaySessionId": item["session"]["PlaySessionId"],
                    },
                )
            item["closed"] = True

    async def __call__(self, row, progress, journal):
        server = self.state.servers.row(row["server_id"])
        config = self.state.servers.config(server)
        if not config.enabled or not config.authorized:
            raise EmbyError("许可", "disabled", "服务器未授权自动播放")
        async with Emby(
            config, server["device"], getattr(self.state, "emby_transport", None)
        ) as client:
            await client.login()
            for item in row["items"]:
                if not item["closed"]:
                    await self.stop(client, item)
                    journal(row)
            if row["seconds"] < row["target"]:
                await self.play_list(row, client, progress, journal)
            for item in row["items"]:
                if config.watch_action != "preserve" and not item.get("verified"):
                    await watch_data(client, item["id"], config.watch_action)
                    item["verified"] = True
                    journal(row)
            row["watch_result"] = (
                "已验证未观看、进度归零" if config.watch_action == "unplayed" else "保留服务器观看状态"
            )

    async def play_list(self, row, client, progress, journal):
        import json

        recent = set()
        for previous in self.state.db.rows(
            "SELECT media FROM tasks WHERE server_id=? AND created>? AND id!=? ORDER BY created DESC LIMIT 32",
            (row["server_id"], time.time() - 7 * 86400, row["id"]),
        ):
            recent.update(i["id"] for i in json.loads(previous["media"]))
        used = {i["id"] for i in row["items"] if i.get("eof")}
        choices = await candidates(client, row["target"] - row["seconds"], used, recent)
        last_problem = None
        for mid, duration, name in choices:
            await client.call("读取媒体详情", "GET", f"Users/{client.user}/Items/{mid}")
            try:
                session, url = await negotiate(client, mid)
            except EmbyError as exc:
                if exc.code != "unplayable":
                    raise
                last_problem = exc
                continue
            item = {
                "id": mid,
                "name": name,
                "session": session,
                "seconds": 0,
                "closed": False,
                "eof": False,
            }
            row["items"].append(item)
            row["stage"] = "读取媒体流"
            journal(row)
            base = row["seconds"]

            def credit(value):
                item["seconds"] = value
                progress(base + value)

            await client.call(
                "开始会话",
                "POST",
                "Sessions/Playing",
                json=session | {"PositionTicks": 0, "IsPaused": False},
            )

            async def heart():
                while True:
                    await asyncio.sleep(self.state.options.heartbeat_seconds)
                    await client.call(
                        "播放心跳",
                        "POST",
                        "Sessions/Playing/Progress",
                        json=session
                        | {"PositionTicks": int(item["seconds"] * TICKS), "IsPaused": False},
                    )

            stream = asyncio.create_task(
                read_stream(
                    url,
                    row["target"] - base,
                    credit,
                    client.http.headers["User-Agent"],
                    self.state.options.stall_seconds,
                    getattr(client, "extra_headers", None),
                )
            )
            pulse = asyncio.create_task(heart())
            try:
                done, _ = await asyncio.wait((stream, pulse), return_when=asyncio.FIRST_COMPLETED)
                for job in done:
                    job.result()
                item["eof"] = True
            finally:
                for job in (stream, pulse):
                    job.cancel()
                await asyncio.gather(stream, pulse, return_exceptions=True)
                await self.stop(client, item)
                journal(row)
            if row["seconds"] >= row["target"]:
                return
        raise last_problem or EmbyError("媒体选择", "insufficient", "可播放媒体不足以完成目标时长")


def routes(app, protected):
    router = APIRouter(prefix="/api/servers", dependencies=protected)

    @router.api_route("/{sid}/watched/{item}", methods=["GET", "POST"])
    async def watched(sid: str, item: str, request: Request, action: str = "preserve"):
        st = app.state
        row = st.servers.row(sid)
        cfg = st.servers.config(row)
        if request.method == "GET":
            action = "preserve"
        if action not in {"preserve", "reset", "unplayed"}:
            raise HTTPException(422, "未知操作")
        if action != "preserve" and (not cfg.authorized or st.tasks.active(sid)):
            raise HTTPException(409, "修改观看状态需要自动化许可和空闲服务器")
        async with Emby(cfg, row["device"], getattr(st, "emby_transport", None)) as client:
            await client.login()
            result = await watch_data(client, item, action)
        if action != "preserve":
            with st.db.transaction() as db:
                db.execute(
                    "INSERT INTO watch_log(server_id,item,action,at) VALUES(?,?,?,?)",
                    (sid, item, action, time.time()),
                )
        return {
            "played": result.get("Played"),
            "position": result.get("PlaybackPositionTicks", 0) / TICKS,
        }

    app.include_router(router)
