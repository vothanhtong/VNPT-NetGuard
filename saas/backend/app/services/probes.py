"""Các phương thức kiểm tra thiết bị. Mỗi probe không bao giờ ném lỗi ra ngoài:
luôn trả ProbeResult để worker xử lý thống nhất.
"""

import asyncio
import re
import time

import httpx

from app.services.evaluator import ProbeResult
from app.services.ssrf import TargetNotAllowed, resolve_checked, url_host

_PING_TIME = re.compile(r"time[=<]([\d.]+)\s*ms")


async def probe_tcp(host: str, port: int, timeout_s: float) -> ProbeResult:
    ip = await resolve_checked(host)
    start = time.perf_counter()
    _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout_s)
    latency = (time.perf_counter() - start) * 1000
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return ProbeResult(ok=True, latency_ms=latency)


async def probe_http(client: httpx.AsyncClient, url: str, timeout_s: float) -> ProbeResult:
    await resolve_checked(url_host(url))
    start = time.perf_counter()
    resp = await client.get(url, timeout=timeout_s, follow_redirects=False)
    latency = (time.perf_counter() - start) * 1000
    if resp.status_code >= 400:
        return ProbeResult(ok=False, latency_ms=latency, error=f"HTTP {resp.status_code}")
    return ProbeResult(ok=True, latency_ms=latency)


async def probe_icmp(host: str, timeout_s: float) -> ProbeResult:
    ip = await resolve_checked(host)
    # iputils ping (Linux, trong container). -W tính bằng giây.
    proc = await asyncio.create_subprocess_exec(
        "ping", "-n", "-c", "1", "-W", str(max(1, round(timeout_s))), ip,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    out, _ = await asyncio.wait_for(proc.communicate(), timeout_s + 1)
    if proc.returncode != 0:
        return ProbeResult(ok=False, error="ICMP timeout")
    m = _PING_TIME.search(out.decode(errors="ignore"))
    return ProbeResult(ok=True, latency_ms=float(m.group(1)) if m else None)


async def run_probe(client: httpx.AsyncClient, kind: str, host: str, port: int | None, timeout_ms: int) -> ProbeResult:
    timeout_s = timeout_ms / 1000
    try:
        if kind == "tcp":
            return await probe_tcp(host, port or 0, timeout_s)
        if kind == "http":
            return await probe_http(client, host, timeout_s)
        if kind == "icmp":
            return await probe_icmp(host, timeout_s)
        return ProbeResult(ok=False, error=f"kiểu probe không hỗ trợ: {kind}")
    except TargetNotAllowed as e:
        return ProbeResult(ok=False, error=str(e))
    except (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException):
        return ProbeResult(ok=False, error="timeout")
    except (OSError, httpx.HTTPError) as e:
        return ProbeResult(ok=False, error=type(e).__name__ + (f": {e}" if str(e) else ""))
