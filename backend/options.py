from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator

from .schema import Form


class Options(Form):
    timezone: str = "Asia/Taipei"
    concurrency: int = Field(default=2, ge=1, le=8)
    flush_seconds: int = Field(default=60, ge=15, le=600)
    heartbeat_seconds: int = Field(default=10, ge=3, le=60)
    stall_seconds: int = Field(default=45, ge=10, le=300)
    cache_kib: int = Field(default=8192, ge=1024, le=65536)
    wal_pages: int = Field(default=512, ge=64, le=4096)
    retention_days: int = Field(default=90, ge=7, le=730)
    log_level: Literal["INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, v):
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("未知 IANA 时区") from None
        return v
