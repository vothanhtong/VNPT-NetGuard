import httpx

from ..config import settings


async def send(client: httpx.AsyncClient, text: str) -> tuple[str, str]:
    if not (settings.telegram_token and settings.telegram_chat_id):
        return "skipped", "TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID chưa cấu hình"
    r = await client.post(
        f"https://api.telegram.org/bot{settings.telegram_token}/sendMessage",
        json={"chat_id": settings.telegram_chat_id, "text": text,
              "parse_mode": "HTML", "disable_web_page_preview": True},
    )
    if r.status_code == 200 and r.json().get("ok"):
        return "ok", f"message_id={r.json()['result']['message_id']}"
    return "failed", f"HTTP {r.status_code}: {r.text}"
