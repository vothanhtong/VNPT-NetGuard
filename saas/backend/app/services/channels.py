"""Gửi thông báo ra kênh ngoài. Thêm kênh mới = thêm một hàm vào SENDERS."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from app.services.ssrf import resolve_checked, url_host


@dataclass(frozen=True)
class Message:
    event: str          # opened | resolved | test
    severity: str
    title: str
    device: str
    incident_id: str | None
    org_id: str

    def text(self) -> str:
        icon = {"opened": "🔴" if self.severity == "critical" else "🟠", "resolved": "🟢", "test": "🔔"}[self.event]
        label = {"opened": "SỰ CỐ", "resolved": "ĐÃ KHÔI PHỤC", "test": "THỬ KÊNH"}[self.event]
        return f"{icon} [{label}] {self.title}\nThiết bị: {self.device}\nMức: {self.severity}"


async def send_webhook(client: httpx.AsyncClient, config: dict, msg: Message) -> None:
    url = config["url"]
    await resolve_checked(url_host(url))
    payload = {
        "event": msg.event,
        "severity": msg.severity,
        "title": msg.title,
        "device": msg.device,
        "incident_id": msg.incident_id,
        "text": msg.text(),
    }
    r = await client.post(url, json=payload, timeout=10, follow_redirects=False)
    r.raise_for_status()


async def send_telegram(client: httpx.AsyncClient, config: dict, msg: Message) -> None:
    r = await client.post(
        f"https://api.telegram.org/bot{config['bot_token']}/sendMessage",
        json={"chat_id": config["chat_id"], "text": msg.text()},
        timeout=10,
    )
    r.raise_for_status()


SENDERS: dict[str, Callable[[httpx.AsyncClient, dict, Message], Awaitable[None]]] = {
    "webhook": send_webhook,
    "telegram": send_telegram,
}

# Trường bí mật: không bao giờ trả nguyên văn qua API
SECRET_FIELDS = {"bot_token"}


def mask_config(config: dict) -> dict:
    return {k: ("••••" + str(v)[-4:] if k in SECRET_FIELDS else v) for k, v in config.items()}
