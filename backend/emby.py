import re

import httpx


class EmbyError(Exception):
    def __init__(self, stage, code, message, retryable=False):
        self.stage, self.code, self.message, self.retryable = stage, str(code), message, retryable
        super().__init__(message)


def key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", value):
        raise EmbyError("响应解析", "invalid_id", "服务器返回无效标识")
    return value


class Emby:
    def __init__(self, server, device, transport=None):
        self.config = server
        self.user = server.user_id
        self.device = device
        self.http = httpx.AsyncClient(
            base_url=server.url + "/",
            timeout=httpx.Timeout(25, connect=8),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers={
                "User-Agent": "EmbyAutoKeepAlive/1.0",
            },
        )
        from .profile_model import ClientHeaders

        profile = server.client or ClientHeaders()
        self.extra_headers = profile.headers if server.profile != "none" else {}
        self.device = profile.device_id or device
        self.http.headers.update(self.extra_headers)
        self.http.headers["User-Agent"] = profile.user_agent or "EmbyAutoKeepAlive/1.0"
        self.http.headers["X-Emby-Authorization"] = (
            f'MediaBrowser Client="Emby Auto KeepAlive", Version="1.0", '
            f'Device="{profile.device or "KeepAlive"}", DeviceId="{self.device}"'
        )
        if server.authentication == "token":
            self.http.headers["X-Emby-Token"] = server.token

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.http.aclose()

    async def call(self, stage, method, path, **kwargs):
        try:
            response = await self.http.request(method, path, **kwargs)
            response.raise_for_status()
            if not response.content:
                return {}
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError
            return data
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            raise EmbyError(stage, code, f"Emby 返回 HTTP {code}", code == 429 or code >= 500) from None
        except httpx.RequestError:
            raise EmbyError(stage, "network", "连接失败或请求超时", True) from None
        except (TypeError, ValueError):
            raise EmbyError(stage, "format", "Emby 响应格式无效") from None

    async def login(self):
        info = await self.call("连接", "GET", "System/Info/Public")
        if self.config.authentication == "password":
            auth = await self.call(
                "认证",
                "POST",
                "Users/AuthenticateByName",
                json={"Username": self.config.username, "Pw": self.config.password},
            )
            if not auth.get("AccessToken"):
                raise EmbyError("认证", "no_token", "服务器未返回访问令牌")
            self.http.headers["X-Emby-Token"] = auth["AccessToken"]
            self.user = auth.get("User", {}).get("Id")
        self.user = key(self.user)
        user = await self.call("认证", "GET", f"Users/{self.user}")
        if user.get("Id") != self.user or user.get("Policy", {}).get("IsDisabled"):
            raise EmbyError("认证", "user", "当前用户无法通过认证")
        return {
            "version": str(info.get("Version", ""))[:64],
            "user": str(user.get("Name", ""))[:128],
            "user_id": self.user,
        }

    async def inspect(self):
        result = await self.login()
        views = await self.call("媒体库", "GET", f"Users/{self.user}/Views")
        items = await self.call(
            "媒体数量",
            "GET",
            f"Users/{self.user}/Items",
            params={
                "Recursive": "true",
                "IncludeItemTypes": "Movie,Episode",
                "Limit": 1,
                "EnableTotalRecordCount": "true",
            },
        )
        return dict(
            result,
            libraries=[
                {"id": key(i["Id"]), "name": str(i.get("Name", ""))[:200]}
                for i in views.get("Items", [])[:256]
            ],
            count=int(items.get("TotalRecordCount", 0)),
        )
