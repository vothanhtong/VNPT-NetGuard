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


def _send_sync(subject: str, body: str) -> str:
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = ", ".join(settings.smtp_to)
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


async def send(subject: str, body: str) -> tuple[str, str]:
    if not settings.smtp_host:
        return "skipped", "SMTP_HOST chưa cấu hình"
    # smtplib là thư viện đồng bộ: chạy trong thread để không chặn event loop
    detail = await asyncio.to_thread(_send_sync, subject, body)
    return "ok", detail


async def deliver(_client: httpx.AsyncClient, o: Outgoing) -> tuple[str, str]:
    return await send(*formatter.email(o.alert, o.level, o.ticket_id, o.escalation))
