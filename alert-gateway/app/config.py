import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _list(name: str) -> list[str]:
    return [x.strip() for x in _env(name).split(",") if x.strip()]


# Tên kênh hợp lệ trong routing.yaml (khớp app/channels/__init__.py::CHANNELS)
KNOWN_CHANNELS = ("telegram", "email", "sms")


@dataclass
class Settings:
    gateway_token: str = field(default_factory=lambda: _env("GATEWAY_TOKEN"))
    db_path: str = field(default_factory=lambda: _env("DB_PATH", "netguard.db"))

    telegram_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str = field(default_factory=lambda: _env("TELEGRAM_CHAT_ID"))

    smtp_host: str = field(default_factory=lambda: _env("SMTP_HOST", "mailpit"))
    smtp_port: int = field(default_factory=lambda: int(_env("SMTP_PORT", "1025")))
    smtp_security: str = field(default_factory=lambda: _env("SMTP_SECURITY", "none"))  # none|starttls|ssl
    smtp_user: str = field(default_factory=lambda: _env("SMTP_USER"))
    smtp_password: str = field(default_factory=lambda: _env("SMTP_PASSWORD"))
    smtp_from: str = field(default_factory=lambda: _env("SMTP_FROM", "netguard@lab.local"))
    smtp_to: list[str] = field(default_factory=lambda: _list("SMTP_TO") or ["noc@lab.local"])

    sms_mode: str = field(default_factory=lambda: _env("SMS_MODE", "mock"))  # mock|android
    sms_gateway_url: str = field(default_factory=lambda: _env("SMS_GATEWAY_URL"))
    sms_gateway_user: str = field(default_factory=lambda: _env("SMS_GATEWAY_USER"))
    sms_gateway_password: str = field(default_factory=lambda: _env("SMS_GATEWAY_PASSWORD"))
    sms_to: list[str] = field(default_factory=lambda: _list("SMS_TO"))
    sms_escalation_to: list[str] = field(default_factory=lambda: _list("SMS_ESCALATION_TO"))

    # Địa chỉ người dùng mở gateway, dùng cho link trong email (vd. http://192.168.1.20:8000)
    app_base_url: str = field(default_factory=lambda: (_env("APP_BASE_URL") or "http://localhost:8000").rstrip("/"))

    routing_file: str = field(default_factory=lambda: _env("ROUTING_FILE", "routing.yaml"))

    # Zabbix API cho NOC Dashboard
    zbx_url: str = field(default_factory=lambda: _env("ZBX_INTERNAL_URL", "http://zabbix-web:8080/api_jsonrpc.php"))
    zbx_user: str = field(default_factory=lambda: _env("ZBX_USER", "Admin"))
    zbx_password: str = field(default_factory=lambda: _env("ZBX_PASSWORD", "zabbix"))
    # Mọi màn hình NOC dùng chung một bản chụp Zabbix trong khoảng này (giây)
    noc_cache_seconds: float = field(default_factory=lambda: float(_env("NOC_CACHE_SECONDS", "2")))
    # Nút "Tạo sự cố demo" (demo.py): token chung với thiết bị mô phỏng. Trống = tắt tính năng.
    demo_token: str = field(default_factory=lambda: _env("DEMO_TOKEN"))

    # Bảo vệ dashboard/API (xem security.py). NOC_PASSWORD trống = không yêu cầu đăng nhập.
    noc_user: str = field(default_factory=lambda: _env("NOC_USER", "noc"))
    noc_password: str = field(default_factory=lambda: _env("NOC_PASSWORD"))
    # Tên máy được phép trong Host header; thêm IP/tên máy nếu mở dashboard từ máy khác. "*" = tắt kiểm tra.
    allowed_hosts: list[str] = field(default_factory=lambda: _list("GATEWAY_ALLOWED_HOSTS")
                                     or ["localhost", "127.0.0.1", "::1", "alert-gateway"])

    def routing(self) -> "Routing":
        raw = yaml.safe_load(Path(self.routing_file).read_text(encoding="utf-8"))
        return Routing.model_validate(raw)


class Correlation(BaseModel):
    flap_window_seconds: int = 600
    flap_max_problems: int = 3
    storm_window_seconds: int = 60
    storm_threshold: int = 10


class Routing(BaseModel):
    """routing.yaml đã kiểm tra. Lỗi gõ tên kênh (vd. 'telegarm') bị báo ngay lúc
    khởi động, thay vì âm thầm 'bỏ qua' khi có sự cố thật."""

    levels: dict[int, str]
    channels: dict[str, list[str]]
    link_down_extra: list[str] = Field(default_factory=list)
    escalation: list[str] = Field(default_factory=list)
    correlation: Correlation = Field(default_factory=Correlation)

    @model_validator(mode="after")
    def _known_channels(self) -> "Routing":
        used = {c for chs in self.channels.values() for c in chs} | set(self.link_down_extra) | set(self.escalation)
        if unknown := used - set(KNOWN_CHANNELS):
            raise ValueError(f"routing.yaml: kênh không hỗ trợ {sorted(unknown)}; hợp lệ: {list(KNOWN_CHANNELS)}")
        return self

    def level_of(self, severity: int) -> str:
        return self.levels.get(severity, "INFO")


settings = Settings()
routing = settings.routing()
