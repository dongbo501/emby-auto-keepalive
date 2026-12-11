from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .profile_model import ClientHeaders


def address(value):
    parts = urlsplit(value)
    if (
        parts.scheme not in {"https", "http"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or any(ord(c) < 33 for c in value)
    ):
        raise ValueError("请输入无凭据、无查询参数的 HTTP(S) 服务地址")
    _ = parts.port
    return value.rstrip("/")


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Server(Form):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(max_length=2000)
    username: str = Field(default="", max_length=128)
    password: str = Field(default="", max_length=512)
    token: str = Field(default="", max_length=2048)
    user_id: str = Field(default="", pattern="^[a-zA-Z0-9_-]{0,128}$")
    authentication: Literal["password", "token"] = "password"
    enabled: bool = True
    authorized: bool = False
    automatic: bool = False
    advance_cycle: bool = True
    cycle_days: int = Field(default=30, ge=1, le=3650)
    target_minutes: float = Field(default=60, ge=0.1, le=1440)
    target_max_minutes: float | None = Field(default=None, ge=0.1, le=1440)
    early_days: int = Field(default=1, ge=0, le=365)
    at: str = Field(default="03:00", pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$")
    jitter_minutes: int = Field(default=0, ge=0, le=720)
    retries: int = Field(default=2, ge=0, le=8)
    libraries: list[str] = Field(default_factory=list, max_length=64)
    types: list[Literal["Movie", "Episode"]] = Field(
        default_factory=lambda: ["Movie", "Episode"], min_length=1, max_length=2
    )
    min_minutes: float = Field(default=1, ge=0, le=1440)
    randomize: bool = True
    quality: Literal["auto", "direct", "remux", "transcode"] = "auto"
    height: int | None = Field(default=None, gt=0)
    bitrate: int | None = Field(default=None, gt=0)
    watch_action: Literal["preserve", "unplayed"] = "preserve"
    notify: bool = True
    bark_override: bool = False
    bark_url: str = "https://api.day.app"
    bark_key: str = Field(default="", max_length=512)
    _bark_url = field_validator("bark_url")(address)
    bark_group: str = Field(default="", max_length=100)
    profile: str = Field(default="default", max_length=64)
    profile_source: str = Field(default="", max_length=200)
    client: ClientHeaders | None = None
    notes: str = Field(default="", max_length=2000)

    _url = field_validator("url")(address)

    @model_validator(mode="after")
    def coherent(self):
        if self.target_max_minutes is not None and self.target_max_minutes < self.target_minutes:
            raise ValueError("随机时长上限须大于或等于目标观看时长")
        if self.early_days >= self.cycle_days:
            raise ValueError("提前天数须小于周期")
        if self.automatic and not self.authorized:
            raise ValueError("启用自动播放前须确认服务器许可")
        return self
