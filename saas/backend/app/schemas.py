import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, model_validator

Role = Literal["owner", "admin", "viewer"]
DeviceKind = Literal["icmp", "tcp", "http"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Auth ----------
class RegisterIn(BaseModel):
    org_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserOut(ORM):
    id: uuid.UUID
    org_id: uuid.UUID
    email: str
    role: Role
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    role: Literal["admin", "viewer"] = "viewer"


# ---------- Devices ----------
class DeviceBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: DeviceKind
    host: str = Field(min_length=1, max_length=255, description="hostname/IP; URL đầy đủ nếu kind=http")
    port: int | None = Field(default=None, ge=1, le=65535)
    interval_s: int = Field(default=60, ge=10, le=3600)
    timeout_ms: int = Field(default=3000, ge=100, le=30000)
    fail_threshold: int = Field(default=3, ge=1, le=20)
    latency_warn_ms: int | None = Field(default=None, ge=1, le=60000)
    enabled: bool = True


def check_target(kind: str | None, host: str | None, port: int | None) -> None:
    if kind == "tcp" and port is None:
        raise ValueError("kind=tcp cần port")
    if kind == "http" and host is not None:
        HttpUrl(host)  # ném lỗi nếu không phải URL hợp lệ


class DeviceCreate(DeviceBase):
    @model_validator(mode="after")
    def _v(self) -> "DeviceCreate":
        check_target(self.kind, self.host, self.port)
        return self


class DeviceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    host: str | None = Field(default=None, min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    interval_s: int | None = Field(default=None, ge=10, le=3600)
    timeout_ms: int | None = Field(default=None, ge=100, le=30000)
    fail_threshold: int | None = Field(default=None, ge=1, le=20)
    latency_warn_ms: int | None = Field(default=None, ge=1, le=60000)
    enabled: bool | None = None


class DeviceOut(DeviceBase, ORM):
    id: uuid.UUID
    status: str
    consecutive_failures: int
    last_checked_at: datetime | None
    last_latency_ms: float | None
    last_error: str | None
    created_at: datetime


class MetricOut(ORM):
    ts: datetime
    ok: bool
    latency_ms: float | None
    error: str | None


# ---------- Incidents ----------
class IncidentOut(ORM):
    id: uuid.UUID
    device_id: uuid.UUID
    device_name: str
    kind: str
    severity: str
    status: str
    title: str
    opened_at: datetime
    acked_at: datetime | None
    resolved_at: datetime | None


# ---------- Channels ----------
class WebhookConfig(BaseModel):
    url: HttpUrl


class TelegramConfig(BaseModel):
    bot_token: str = Field(pattern=r"^\d+:[A-Za-z0-9_-]{20,}$")
    chat_id: str = Field(min_length=1, max_length=64)


class ChannelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["webhook", "telegram"]
    config: dict
    min_severity: Literal["warning", "critical"] = "warning"
    enabled: bool = True

    @model_validator(mode="after")
    def _v(self) -> "ChannelCreate":
        model = WebhookConfig if self.kind == "webhook" else TelegramConfig
        self.config = model.model_validate(self.config).model_dump(mode="json")
        return self


class ChannelOut(ORM):
    id: uuid.UUID
    name: str
    kind: str
    config: dict
    min_severity: str
    enabled: bool
    created_at: datetime


# ---------- Summary ----------
class SummaryOut(BaseModel):
    devices: dict[str, int]
    open_incidents: dict[str, int]
