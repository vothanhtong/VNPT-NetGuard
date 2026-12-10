"""Chặn SSRF: trong SaaS, người dùng tự nhập host/URL nên không được phép trỏ vào
mạng nội bộ của nhà cung cấp (metadata cloud 169.254.169.254, DB, API nội bộ...).
"""

import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import get_settings


class TargetNotAllowed(Exception):
    pass


def _is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return addr.is_global and not addr.is_multicast


async def resolve_checked(host: str) -> str:
    """Phân giải host -> IP; từ chối IP không công khai (trừ khi cấu hình cho phép)."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise OSError(f"không phân giải được {host}") from e
    ip = infos[0][4][0]
    if not get_settings().allow_private_targets:
        for info in infos:
            if not _is_public(info[4][0]):
                raise TargetNotAllowed(f"địa chỉ {info[4][0]} không được phép")
    return ip


def url_host(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise TargetNotAllowed("URL phải là http(s)://host/...")
    return parsed.hostname
