"""Registry kênh gửi. Thêm kênh mới = 1 module có `deliver()` + `status()`,
đăng ký vào CHANNELS và KNOWN_CHANNELS (config.py), rồi dùng tên đó trong routing.yaml."""

from collections.abc import Awaitable, Callable

import httpx

from ..config import KNOWN_CHANNELS
from . import email, sms, telegram
from .base import Outgoing

Deliver = Callable[[httpx.AsyncClient, Outgoing], Awaitable[tuple[str, str]]]

CHANNELS: dict[str, Deliver] = {
    "telegram": telegram.deliver,
    "email": email.deliver,
    "sms": sms.deliver,
}
assert set(CHANNELS) == set(KNOWN_CHANNELS), "CHANNELS và KNOWN_CHANNELS phải khớp"


def status() -> dict[str, str]:
    """Trạng thái cấu hình từng kênh cho NOC Dashboard."""
    return {"sms": sms.status(), "email": email.status(), "telegram": telegram.status()}


__all__ = ["CHANNELS", "Outgoing", "status"]
