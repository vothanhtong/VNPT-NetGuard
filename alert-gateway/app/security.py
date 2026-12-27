"""Lớp bảo vệ HTTP của Alert Gateway và che bí mật trong log.

1. Kiểm tra Host header (chống DNS rebinding): một trang web độc hại mà trực ca mở
   có thể "đổi" tên miền của nó sang 127.0.0.1 rồi gọi /api/ack bằng trình duyệt
   của trực ca. Chỉ chấp nhận các tên máy trong GATEWAY_ALLOWED_HOSTS.
2. Chặn CSRF: lệnh thay đổi dữ liệu (POST/PATCH/DELETE) mà trình duyệt gửi từ trang khác
   (Origin không trùng Host) bị từ chối. Zabbix, curl không gửi Origin nên không ảnh hưởng.
3. HTTP Basic cho dashboard và API (bật khi đặt NOC_PASSWORD). /webhook/zabbix đã có
   token riêng, /health để Docker kiểm tra, nên không cần.
4. Che token: URL Telegram chứa nguyên bot token (api.telegram.org/bot<TOKEN>/...).
"""

import base64
import binascii
import hmac
import logging
import re
from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
MAX_BODY = 256 * 1024
PUBLIC_PATHS = frozenset({"/webhook/zabbix", "/health"})

_SECRETS = [
    (re.compile(r"(/bot)\d+:[A-Za-z0-9_-]+"), r"\1<redacted>"),      # Telegram bot token trong URL
    (re.compile(r"(://)[^/\s:@]+:[^/\s@]+@"), r"\1<redacted>@"),     # user:pass@host trong URL
]


def redact(text: str) -> str:
    for pattern, repl in _SECRETS:
        text = pattern.sub(repl, text)
    return text


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        clean = redact(msg)
        if clean != msg:
            record.msg, record.args = clean, ()
        return True


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for h in logging.getLogger().handlers:
        h.addFilter(RedactFilter())
    # httpx ghi mọi request ở mức INFO, kèm URL đầy đủ (có bot token)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def _hostname(host_header: str) -> str:
    h = host_header.strip().lower()
    if h.startswith("["):                       # IPv6: [::1]:8000
        return h[1:h.find("]")] if "]" in h else h
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def _netloc(origin: str) -> str:
    """host[:port] của Origin, bỏ cổng mặc định như trình duyệt làm với header Host."""
    u = urlsplit(origin)
    return u.netloc.lower().removesuffix({"http": ":80", "https": ":443"}.get(u.scheme, ""))


class Guard:
    """ASGI middleware thuần (không dùng BaseHTTPMiddleware để không ảnh hưởng BackgroundTasks)."""

    def __init__(self, app: ASGIApp, allowed_hosts: list[str], user: str, password: str):
        self.app = app
        self.any_host = "*" in allowed_hosts
        self.allowed = {h.lower() for h in allowed_hosts}
        self.user, self.password = user.encode(), password.encode()

    def _auth_ok(self, header: bytes | None) -> bool:
        if not header or not header[:6].lower() == b"basic ":
            return False
        try:
            user, _, pw = base64.b64decode(header[6:].strip(), validate=True).partition(b":")
        except (binascii.Error, ValueError):
            return False
        # So sánh cả hai, hằng thời gian: không lộ phần nào đúng qua thời gian phản hồi
        return hmac.compare_digest(user, self.user) & hmac.compare_digest(pw, self.password)

    @staticmethod
    def _bad_write(headers: dict[bytes, bytes]) -> tuple[int, str] | None:
        origin = headers.get(b"origin", b"").decode("latin-1")
        host = headers.get(b"host", b"").decode("latin-1").lower()
        # "same-site" cũng chặn: Mailpit, Zabbix, Grafana cùng tên máy nhưng khác cổng
        if (origin and _netloc(origin) != host) or headers.get(b"sec-fetch-site") in (b"cross-site", b"same-site"):
            return 403, "Yêu cầu từ trang khác bị từ chối"
        if b"transfer-encoding" in headers:
            return 411, "Cần Content-Length"
        length = headers.get(b"content-length", b"0")
        if not length.isdigit() or int(length) > MAX_BODY:
            return 413, "Dữ liệu quá lớn"
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        if not self.any_host and _hostname(headers.get(b"host", b"").decode("latin-1")) not in self.allowed:
            await PlainTextResponse("Invalid host header", status_code=400)(scope, receive, send)
            return
        if scope["method"] not in SAFE_METHODS and (err := self._bad_write(headers)):
            await PlainTextResponse(err[1], status_code=err[0])(scope, receive, send)
            return
        if self.password and scope["path"] not in PUBLIC_PATHS and not self._auth_ok(headers.get(b"authorization")):
            await PlainTextResponse("Cần đăng nhập", status_code=401,
                                    headers={"WWW-Authenticate": 'Basic realm="VNPT-NetGuard NOC", charset="UTF-8"'}
                                    )(scope, receive, send)
            return
        await self.app(scope, receive, send)
