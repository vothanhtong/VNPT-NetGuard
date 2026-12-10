"""Gửi SMS.

- mock    : chỉ ghi log (demo khi chưa có điện thoại/modem)
- android : app "SMS Gateway for Android" (https://sms-gate.app), chế độ Local Server:
            POST http://<ip-điện-thoại>:8080/message  (Basic Auth)
"""
import logging

import httpx

from .. import formatter
from ..config import settings
from . import _http
from .base import Outgoing

log = logging.getLogger("netguard.sms")


def status() -> str:
    return settings.sms_mode if settings.sms_to else "off"


def recipients(escalation: bool) -> list[str]:
    """Leo thang gửi cho trưởng ca (SMS_ESCALATION_TO), không có thì dùng SMS_TO."""
    return (settings.sms_escalation_to or settings.sms_to) if escalation else settings.sms_to


async def send(client: httpx.AsyncClient, text: str, numbers: list[str]) -> tuple[str, str]:
    if not numbers:
        return "skipped", "SMS_TO chưa cấu hình"

    if settings.sms_mode == "mock":
        log.warning("[SMS MOCK] -> %s : %s", ",".join(numbers), text)
        return "ok", f"mock to={','.join(numbers)}"

    if settings.sms_mode == "android":
        r = await _http.post(
            client,
            f"{settings.sms_gateway_url.rstrip('/')}/message",
            auth=(settings.sms_gateway_user, settings.sms_gateway_password),
            json={"message": text, "phoneNumbers": numbers},
        )
        if r.status_code in (200, 201, 202):
            try:
                msg_id = r.json().get("id", "?")
            except ValueError:  # đã gửi thành công, chỉ là body không phải JSON
                msg_id = "?"
            return "ok", f"to={','.join(numbers)} id={msg_id}"
        return "failed", f"HTTP {r.status_code}: {r.text}"

    return "skipped", f"SMS_MODE không hợp lệ: {settings.sms_mode}"


async def deliver(client: httpx.AsyncClient, o: Outgoing) -> tuple[str, str]:
    text = formatter.sms(o.alert, o.level, o.ticket_id, o.escalation)
    return await send(client, text, recipients(o.escalation))
