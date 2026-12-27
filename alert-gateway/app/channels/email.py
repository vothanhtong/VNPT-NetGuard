import asyncio
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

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


def _send_sync(subject: str, body: str, to: list[str], message_id: str = "") -> str:
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    # Gửi lại cùng một thư dùng cùng Message-ID để hộp thư nhận ra bản trùng (nếu có)
    msg["Message-ID"] = message_id or make_msgid(domain="netguard")
    msg.set_content(body)

    if settings.smtp_security == "ssl":
        smtp = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=ssl.create_default_context(), timeout=15)
    else:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
    accepted = False
    refused: dict = {}
    try:
        with smtp:
            if settings.smtp_security == "starttls":
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            refused = smtp.send_message(msg) or {}
            accepted = True
    except (smtplib.SMTPException, OSError):
        if not accepted:        # máy chủ đã nhận thư, chỉ lỗi lúc ngắt kết nối: coi là đã gửi, không gửi lại
            raise
    return f"to={msg['To']}" + (f"; bị từ chối: {', '.join(refused)}" if refused else "")


async def send_to(subject: str, body: str, to: list[str], message_id: str = "") -> tuple[str, str]:
    """Gửi đúng các địa chỉ trong `to`, KHÔNG kèm SMTP_TO (thư của phiếu chỉ dành cho người liên quan)."""
    if not settings.smtp_host:
        return "skipped", "SMTP_HOST chưa cấu hình"
    # smtplib là thư viện đồng bộ: chạy trong thread để không chặn event loop
    return "ok", await asyncio.to_thread(_send_sync, subject, body, to, message_id)


async def send(subject: str, body: str, extra: tuple[str, ...] | list[str] = ()) -> tuple[str, str]:
    return await send_to(subject, body, recipients(extra))


async def deliver(_client: httpx.AsyncClient, o: Outgoing) -> tuple[str, str]:
    return await send(*formatter.email(o.alert, o.level, o.ticket_id, o.escalation, o.resolved_by),
                      o.recipients)
