import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .headers import MASK, normalized, secret_value, sensitive

FORBIDDEN = {
    "xforwardedfor",
    "xrealip",
    "xhttpmethodoverride",
    "xoriginalurl",
    "xrewriteurl",
    "xforwardedhost",
    "xforwardedproto",
    "xaccelredirect",
    "xoriginalforwardedfor",
    "xsendfile",
}


def allowed(name, value):
    low = name.lower()
    return (
        bool(re.fullmatch("[A-Za-z0-9-]{1,64}", name))
        and (low in {"accept", "accept-language", "cache-control"} or low.startswith("x-"))
        and not sensitive(name)
        and normalized(name) not in FORBIDDEN
        and not low.startswith(
            ("x-emby-", "x-mediabrowser-", "x-forwarded-", "x-proxy-", "x-original-", "x-accel-")
        )
        and value != MASK
        and not secret_value(value)
        and bool(re.fullmatch(r"[ -~]{0,512}", value))
    )


class ClientHeaders(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client: str = Field(default="Emby Auto KeepAlive", max_length=100)
    version: str = Field(default="1.0", max_length=64)
    device: str = Field(default="KeepAlive", max_length=128)
    device_id: str = Field(default="", max_length=128)
    user_agent: str = Field(default="EmbyAutoKeepAlive/1.0", max_length=256)
    headers: dict[str, str] = Field(default_factory=dict, max_length=32)

    @field_validator("client", "version", "device", "device_id", "user_agent")
    @classmethod
    def printable(cls, value):
        if not re.fullmatch(r"[ -~]*", value) or '"' in value or "\\" in value or secret_value(value):
            raise ValueError("客户端字段仅支持无凭据的可打印 ASCII")
        return value

    @field_validator("headers")
    @classmethod
    def valid(cls, values):
        if len({key.lower() for key in values}) != len(values) or not all(
            allowed(k, v) for k, v in values.items()
        ):
            raise ValueError("请求头含受限字段、重复名称或无效值")
        return values


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    source: str = Field(min_length=1, max_length=200)
    scope: str = Field(min_length=1, max_length=300)
    kind: Literal["own", "authorized"] = "own"
    authorized: Literal[True]
    client: ClientHeaders = Field(default_factory=ClientHeaders)
