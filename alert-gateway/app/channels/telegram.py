import httpx

from .. import formatter
from ..config import settings
from . import _http
from .base import Outgoing


def status() -> str:
    return "on" if settings.telegram_token and settings.telegram_chat_id else "off"


async def send(client: httpx.AsyncClient, text: str) -> tuple[str, str]:
    if status() == "off":
        return "skipped", "TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID chưa cấu hình"
    r = await _http.post(
        client,
        f"https://api.telegram.org/bot{settings.telegram_token}/sendMessage",
        json={"chat_id": settings.telegram_chat_id, "text": text,
              "parse_mode": "HTML", "disable_web_page_preview": True},
    )
    if r.status_code == 200 and r.json().get("ok"):
        return "ok", f"message_id={r.json()['result']['message_id']}"
    return "failed", f"HTTP {r.status_code}: {r.text}"


async def deliver(client: httpx.AsyncClient, o: Outgoing) -> tuple[str, str]:
    return await send(client, formatter.telegram(o.alert, o.level, o.ticket_id, o.escalation))
