"""Máy trạng thái thiết bị — hàm thuần, không I/O, để test đầy đủ.

Trạng thái suy ra tập "điều kiện đang hoạt động":
    down     -> {down}
    degraded -> {latency}
    up/unknown -> {}
Sự cố cần mở/đóng = hiệu hai tập điều kiện trước và sau. Nhờ vậy mỗi lần chuyển
trạng thái chỉ sinh đúng một sự kiện, không lặp cảnh báo ở mỗi chu kỳ probe.
"""

from dataclasses import dataclass, field

_CONDITIONS = {"down": {"down"}, "degraded": {"latency"}}
SEVERITY = {"down": "critical", "latency": "warning"}


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    latency_ms: float | None = None
    error: str | None = None


@dataclass(frozen=True)
class Transition:
    status: str
    consecutive_failures: int
    open: list[str] = field(default_factory=list)     # loại sự cố cần mở
    resolve: list[str] = field(default_factory=list)  # loại sự cố cần đóng


def evaluate(
    prev_status: str,
    prev_failures: int,
    result: ProbeResult,
    fail_threshold: int,
    latency_warn_ms: int | None,
) -> Transition:
    if not result.ok:
        failures = prev_failures + 1
        # Chưa đủ ngưỡng thì giữ nguyên trạng thái để chống "flapping"
        status = "down" if failures >= fail_threshold else prev_status
    else:
        failures = 0
        slow = latency_warn_ms is not None and result.latency_ms is not None and result.latency_ms > latency_warn_ms
        status = "degraded" if slow else "up"

    before = _CONDITIONS.get(prev_status, set())
    after = _CONDITIONS.get(status, set())
    return Transition(
        status=status,
        consecutive_failures=failures,
        open=sorted(after - before),
        resolve=sorted(before - after),
    )


def incident_title(kind: str, device_name: str, result: ProbeResult, latency_warn_ms: int | None) -> str:
    if kind == "down":
        reason = f": {result.error}" if result.error else ""
        return f"{device_name} mất kết nối{reason}"[:255]
    return f"{device_name} trễ cao {result.latency_ms:.0f} ms (ngưỡng {latency_warn_ms} ms)"[:255]
