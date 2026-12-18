import asyncio
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from .. import formatter
from ..config import settings
from .base import Outgoing


def status() -> str:
    return settings.smtp_host or "off"


def recipients(extra: tuple[str, ...] | list[str] = ()) -> list[str]:
    """SMTP_TO + email thêm từ dashboard, bỏ trùng (không phân biệt hoa thường), giữ thứ tự."""
    seen, out = set(), []
    for addr in (*settings.smtp_to, *extra):
        if addr.lower() not in seen:
            seen.add(addr.lower())
            out.append(addr)
    return out


def _send_sync(subject: str, body: str, to: list[str]) -> str:
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(body)

    if settings.smtp_security == "ssl":
        smtp = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=ssl.create_default_context(), timeout=15)
    else:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
    with smtp:
        if settings.smtp_security == "starttls":
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg)
    return f"to={msg['To']}"


async def send(subject: str, body: str, extra: tuple[str, ...] | list[str] = ()) -> tuple[str, str]:
    if not settings.smtp_host:
        return "skipped", "SMTP_HOST chưa cấu hình"
    # smtplib là thư viện đồng bộ: chạy trong thread để không chặn event loop
    detail = await asyncio.to_thread(_send_sync, subject, body, recipients(extra))
    return "ok", detail


async def deliver(_client: httpx.AsyncClient, o: Outgoing) -> tuple[str, str]:
    return await send(*formatter.email(o.alert, o.level, o.ticket_id, o.escalation, o.resolved_by),
                      o.recipients)
