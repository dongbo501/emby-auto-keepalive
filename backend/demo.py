"""Single-account, single-film Emby fixture for an explicit capture session."""

import hmac
import json
import re
import secrets
from pathlib import Path
from urllib.parse import parse_qs
from uuid import uuid4

from fastapi import Request, Response
from fastapi.responses import FileResponse, JSONResponse

LIBRARY = "1001"
MOVIE = "1002"
TITLE = "KeepAlive 播放测试"
TICKS = 300_000_000
STREAMS = [
    {
        "Type": "Video",
        "Index": 0,
        "Codec": "h264",
        "Width": 640,
        "Height": 360,
        "Profile": "Constrained Baseline",
        "Level": 30,
        "AverageFrameRate": 24,
        "RealFrameRate": 24,
        "PixelFormat": "yuv420p",
        "IsDefault": True,
    },
    {
        "Type": "Audio",
        "Index": 1,
        "Codec": "aac",
        "Profile": "LC",
        "Channels": 2,
        "ChannelLayout": "stereo",
        "SampleRate": 48000,
        "IsDefault": True,
    },
]


def error(code, message):
    return JSONResponse(
        {"ResponseStatus": {"ErrorCode": str(code), "Message": message}}, status_code=code
    )


def result(items):
    return {"Items": items, "TotalRecordCount": len(items), "StartIndex": 0}


class Demo:
    def __init__(self, directory=Path("/srv/demo")):
        self.directory = directory
        self.password = None
        self.token = None
        self.server_id = uuid4().hex
        self.user_id = uuid4().hex
        self.run_id = None

    @property
    def video(self):
        return self.directory / "demo.mp4"

    def start(self):
        if not self.video.is_file():
            raise ValueError("镜像缺少演示视频，请重新构建")
        if not self.password:
            self.password = f"{secrets.randbelow(10**10):010d}"
            self.token = secrets.token_hex(24)
            self.run_id = uuid4().hex
        return self.credentials()

    def stop(self):
        self.password = self.token = self.run_id = None
        return {"active": False}

    def credentials(self):
        if not self.password:
            return {"active": False}
        return {
            "active": True,
            "username": "demo",
            "password": self.password,
            "title": TITLE,
            "run_id": self.run_id,
        }

    def user(self):
        return {
            "Name": "demo",
            "Id": self.user_id,
            "ServerId": self.server_id,
            "HasPassword": True,
            "HasConfiguredPassword": True,
            "HasConfiguredEasyPassword": False,
            "Configuration": {"EnableNextEpisodeAutoPlay": False, "GroupedFolders": []},
            "Policy": {
                "IsAdministrator": False,
                "IsDisabled": False,
                "IsHidden": False,
                "EnableMediaPlayback": True,
                "EnableAllFolders": True,
                "EnabledFolders": [],
                "EnableContentDownloading": False,
                "EnableRemoteAccess": True,
            },
        }

    def session(self):
        return {
            "Id": self.run_id,
            "ServerId": self.server_id,
            "UserId": self.user_id,
            "UserName": "demo",
            "PlayableMediaTypes": ["Video"],
            "SupportsRemoteControl": False,
        }

    def authorized(self, request):
        auth = request.headers.get("X-Emby-Authorization") or request.headers.get("Authorization", "")
        match = re.search(r'(?:^|[,\s])Token\s*=\s*"([^"]*)"', auth, re.I)
        candidates = (
            request.headers.get("X-Emby-Token"),
            request.headers.get("X-MediaBrowser-Token"),
            request.query_params.get("api_key"),
            request.query_params.get("X-Emby-Token"),
            match[1] if match else None,
            auth[7:] if auth.lower().startswith("bearer ") else None,
        )
        return any(v and hmac.compare_digest(v.encode(), self.token.encode()) for v in candidates)

    async def login(self, request):
        # Parse only this credential check. Never copy the body into the collector.
        content = bytearray()
        async for chunk in request.stream():
            if len(content) + len(chunk) > 8192:
                return error(413, "登录请求过大")
            content.extend(chunk)
        try:
            if "application/x-www-form-urlencoded" in request.headers.get("content-type", ""):
                fields = {k: v[0] for k, v in parse_qs(content.decode(), max_num_fields=12).items()}
            else:
                fields = json.loads(content)
            fields = {k.lower(): v for k, v in fields.items()}
            name, pw = fields.get("username"), fields.get("pw")
        except (ValueError, UnicodeError, AttributeError):
            return error(400, "登录请求格式错误")
        if (
            name != "demo"
            or not isinstance(pw, str)
            or not self.password
            or not hmac.compare_digest(pw.encode(), self.password.encode())
        ):
            return error(401, "演示账号或密码不正确")
        return JSONResponse(
            {
                "User": self.user(),
                "SessionInfo": self.session(),
                "AccessToken": self.token,
                "ServerId": self.server_id,
            }
        )

    def source(self, request):
        relative = f"/emby/Videos/{MOVIE}/stream.mp4?static=true&api_key={self.token}"
        size = self.video.stat().st_size
        return {
            "Id": MOVIE,
            "ItemId": MOVIE,
            "Name": TITLE,
            "Protocol": "Http",
            "Type": "Default",
            "Container": "mp4",
            "Path": str(request.base_url).rstrip("/") + relative,
            "DirectStreamUrl": relative,
            "RunTimeTicks": TICKS,
            "Size": size,
            "Bitrate": size * 8 // 30,
            "MediaStreams": STREAMS,
            "DefaultAudioStreamIndex": 1,
            "SupportsProbing": True,
            "SupportsDirectPlay": True,
            "SupportsDirectStream": True,
            "SupportsTranscoding": False,
            "IsRemote": False,
        }

    def item(self, request, folder=False):
        info = {
            "Id": LIBRARY if folder else MOVIE,
            "Name": "演示媒体库" if folder else TITLE,
            "ServerId": self.server_id,
            "IsFolder": folder,
            "Type": "CollectionFolder" if folder else "Movie",
            "LocationType": "FileSystem",
            "ImageTags": {"Primary": "demo1"},
            "BackdropImageTags": [],
            "UserData": {
                "Played": False,
                "IsFavorite": False,
                "PlaybackPositionTicks": 0,
                "PlayCount": 0,
            },
        }
        if folder:
            return info | {"CollectionType": "movies", "ChildCount": 1, "RecursiveItemCount": 1}
        source = self.source(request)
        return info | {
            "MediaType": "Video",
            "VideoType": "VideoFile",
            "Container": "mp4",
            "ParentId": LIBRARY,
            "RunTimeTicks": TICKS,
            "MediaSources": [source],
            "MediaStreams": STREAMS,
            "CanDelete": False,
            "Path": source["Path"],
            "PlayAccess": "Full",
            "Overview": "30 秒动态测试片，H.264 视频与 AAC 音轨。",
        }

    async def dispatch(self, request: Request):
        """Return None for ordinary capture paths, even while a demo is active."""
        if not self.password:
            return None
        path = request.url.path.strip("/").lower()
        prefix = path.split("/", 1)[0]
        if prefix in {"emby", "mediabrowser"}:
            path = path.partition("/")[2]
        elif prefix not in {
            "system",
            "users",
            "items",
            "videos",
            "sessions",
            "library",
            "userviews",
            "shows",
            "genres",
            "artists",
            "displaypreferences",
            "branding",
            "persons",
            "playlists",
            "search",
            "sync",
        }:
            return None
        request.state.demo_run = self.run_id
        if request.method == "OPTIONS":
            return Response(status_code=204)
        if path == "system/info/public":
            return JSONResponse(
                {
                    "Id": self.server_id,
                    "ServerName": "KeepAlive 演示",
                    "Version": "4.8.10.0",
                    "ProductName": "Emby Server",
                    "LocalAddress": str(request.base_url).rstrip("/"),
                    "StartupWizardCompleted": True,
                    "WanAddress": "",
                }
            )
        if path == "system/ping":
            return Response("Emby Server", media_type="text/plain")
        if path == "users/public":
            return JSONResponse([self.user()])
        if path == "users/authenticatebyname" and request.method == "POST":
            return await self.login(request)
        if not self.authorized(request):
            return error(401, "请使用演示账号登录")
        uid = f"users/{self.user_id}"
        if path in {uid, "users/me"}:
            return JSONResponse(self.user())
        if path == "system/info":
            return JSONResponse(
                {
                    "Id": self.server_id,
                    "ServerName": "KeepAlive 演示",
                    "Version": "4.8.10.0",
                    "OperatingSystem": "Linux",
                }
            )
        if path in {
            f"{uid}/views",
            "userviews",
            "library/mediafolders",
            "library/virtualfolders/query",
        }:
            return JSONResponse(result([self.item(request, True)]))
        if path == f"{uid}/items/root":
            return JSONResponse(self.item(request, True) | {"Id": "0", "Type": "UserRootFolder"})
        if path in {f"{uid}/items/latest", "items/latest"}:
            return JSONResponse([self.item(request)])
        if path in {
            f"{uid}/items/resume",
            "items/resume",
            "shows/nextup",
            "shows/upcoming",
            "genres",
            "persons",
            "artists",
            "playlists",
        }:
            return JSONResponse(result([]))
        if path in {f"{uid}/items", "items"}:
            query = {k.lower(): v.lower() for k, v in request.query_params.items()}
            types = set(filter(None, query.get("includeitemtypes", "").split(",")))
            folder = bool(types & {"collectionfolder", "folder", "userrootfolder"})
            items = (
                [self.item(request, folder)]
                if not types or folder or "movie" in types or "video" in types
                else []
            )
            if (
                query.get("filters") in {"isfavorite", "isresumable", "isplayed"}
                or query.get("isfavorite") == "true"
            ):
                items = []
            return JSONResponse(result(items))
        if path == "search/hints":
            return JSONResponse(
                {"SearchHints": [self.item(request) | {"ItemId": MOVIE}], "TotalRecordCount": 1}
            )
        if path in {
            f"{uid}/items/{MOVIE}",
            f"items/{MOVIE}",
            f"{uid}/items/{LIBRARY}",
            f"items/{LIBRARY}",
        }:
            return JSONResponse(self.item(request, path.endswith("/" + LIBRARY)))
        if path == f"items/{MOVIE}/playbackinfo":
            return JSONResponse({"PlaySessionId": uuid4().hex, "MediaSources": [self.source(request)]})
        if path in {
            f"videos/{MOVIE}/stream",
            f"videos/{MOVIE}/stream.mp4",
            f"items/{MOVIE}/download",
            f"videos/{MOVIE}/original.mp4",
            f"videos/{MOVIE}/original",
        } and request.method in {"HEAD", "GET"}:
            request.state.demo_media = True
            return FileResponse(self.video, media_type="video/mp4")
        if re.fullmatch(rf"items/({LIBRARY}|{MOVIE})/images/(primary|thumb|backdrop)(/\d+)?", path):
            return FileResponse(self.directory / "poster.jpg", media_type="image/jpeg")
        if path in {
            "sessions/playing",
            "sessions/playing/progress",
            "sessions/playing/stopped",
            "sessions/playing/ping",
            "sessions/capabilities",
            "sessions/capabilities/full",
            "sessions/logout",
            "videos/activeencodings",
        }:
            return Response(status_code=204)
        if path == "sessions":
            return JSONResponse([self.session()])
        if path.startswith("displaypreferences/"):
            return JSONResponse(
                {
                    "Id": path.rsplit("/", 1)[-1],
                    "CustomPrefs": {},
                    "SortBy": "SortName",
                    "SortOrder": "Ascending",
                }
            )
        if path in {"branding/configuration", "system/configuration"}:
            return JSONResponse({})
        return error(404, "此接口不在演示片库内")
