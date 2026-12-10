"""POST có retry cho các kênh gửi qua HTTP (Telegram, SMS Gateway).

Chỉ thử lại lỗi TẠM THỜI: lỗi mạng/timeout, 429 (bị giới hạn tần suất) và 5xx.
Lỗi 4xx khác (sai token, sai chat_id...) trả về ngay vì thử lại cũng vô ích.
Tổng thời gian chờ tối đa ~1.5s (0.5s + 1s), tôn trọng Retry-After nếu có (tối đa 5s).
"""

import asyncio

import httpx

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


def _retry_after(r: httpx.Response) -> float | None:
    if v := r.headers.get("Retry-After"):
        try:
            return float(v)
        except ValueError:
            return None
    try:  # Telegram: {"parameters": {"retry_after": N}}
        return float(r.json()["parameters"]["retry_after"])
    except (ValueError, KeyError, TypeError):
        return None


async def post(client: httpx.AsyncClient, url: str, *, attempts: int = 3, base_delay: float = 0.5,
               **kwargs) -> httpx.Response:
    for attempt in range(attempts):
        last = attempt == attempts - 1
        try:
            r = await client.post(url, **kwargs)
        except httpx.TransportError:
            if last:
                raise
            delay = base_delay * 2 ** attempt
        else:
            if r.status_code not in RETRY_STATUS or last:
                return r
            delay = _retry_after(r) or base_delay * 2 ** attempt
        await asyncio.sleep(min(delay, 5.0))
    raise AssertionError("unreachable")
