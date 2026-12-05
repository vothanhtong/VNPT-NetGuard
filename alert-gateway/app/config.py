import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _list(name: str) -> list[str]:
    return [x.strip() for x in _env(name).split(",") if x.strip()]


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

    routing_file: str = field(default_factory=lambda: _env("ROUTING_FILE", "routing.yaml"))

    def routing(self) -> dict:
        return yaml.safe_load(Path(self.routing_file).read_text(encoding="utf-8"))


settings = Settings()
routing = settings.routing()
