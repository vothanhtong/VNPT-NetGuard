"""Gửi SMS.

- mock    : chỉ ghi log (demo khi chưa có điện thoại/modem)
- android : app "SMS Gateway for Android" (https://sms-gate.app), chế độ Local Server:
            POST http://<ip-điện-thoại>:8080/message  (Basic Auth)
"""
import logging

import httpx

from ..config import settings

log = logging.getLogger("netguard.sms")


async def send(client: httpx.AsyncClient, text: str, numbers: list[str]) -> tuple[str, str]:
    if not numbers:
        return "skipped", "SMS_TO chưa cấu hình"

    if settings.sms_mode == "mock":
        log.warning("[SMS MOCK] -> %s : %s", ",".join(numbers), text)
        return "ok", f"mock to={','.join(numbers)}"

    if settings.sms_mode == "android":
        r = await client.post(
            f"{settings.sms_gateway_url.rstrip('/')}/message",
            auth=(settings.sms_gateway_user, settings.sms_gateway_password),
            json={"message": text, "phoneNumbers": numbers},
        )
        if r.status_code in (200, 201, 202):
            return "ok", f"to={','.join(numbers)} id={r.json().get('id', '?')}"
        return "failed", f"HTTP {r.status_code}: {r.text}"

    return "skipped", f"SMS_MODE không hợp lệ: {settings.sms_mode}"
