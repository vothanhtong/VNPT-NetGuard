"""Bộ lập lịch probe, dùng PostgreSQL làm hàng đợi.

Nhiều worker chạy song song an toàn nhờ `FOR UPDATE SKIP LOCKED`: mỗi worker
"thuê" một lô thiết bị đến hạn bằng cách đẩy next_check_at lên trước, nên hai
worker không bao giờ probe trùng một thiết bị. Worker chết giữa chừng thì
thiết bị đó tự được probe lại ở chu kỳ sau. Scale ngang = tăng số replica.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.evaluator import SEVERITY, ProbeResult, evaluate, incident_title
from app.services.probes import run_probe

log = logging.getLogger("netguard.scheduler")

_CLAIM = text("""
    WITH due AS (
        SELECT id FROM devices
        WHERE enabled AND next_check_at <= now()
        ORDER BY next_check_at
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    UPDATE devices d
    SET next_check_at = now() + make_interval(secs => d.interval_s)
    FROM due WHERE d.id = due.id
    RETURNING d.id, d.org_id, d.name, d.kind, d.host, d.port, d.timeout_ms,
              d.fail_threshold, d.latency_warn_ms
""")

_ENQUEUE = text("""
    INSERT INTO notifications (org_id, incident_id, channel_id, event)
    SELECT :org_id, :incident_id, c.id, :event FROM channels c
    WHERE c.org_id = :org_id AND c.enabled
      AND (c.min_severity = 'warning' OR :severity = 'critical')
""")


@dataclass(frozen=True)
class DueDevice:
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    kind: str
    host: str
    port: int | None
    timeout_ms: int
    fail_threshold: int
    latency_warn_ms: int | None


async def claim_due(session: AsyncSession, batch: int) -> list[DueDevice]:
    rows = (await session.execute(_CLAIM, {"batch": batch})).all()
    await session.commit()
    return [DueDevice(*r) for r in rows]


async def apply_result(session: AsyncSession, dev: DueDevice, result: ProbeResult) -> None:
    """Ghi metric + cập nhật trạng thái + mở/đóng sự cố + xếp thông báo, trong MỘT transaction."""
    now = datetime.now(UTC)
    # Khoá hàng thiết bị để đọc trạng thái trước đó nhất quán
    row = (await session.execute(
        text("SELECT status, consecutive_failures, enabled FROM devices WHERE id = :id FOR UPDATE"),
        {"id": dev.id},
    )).first()
    if row is None or not row.enabled:  # thiết bị bị xoá/tắt trong lúc đang probe
        await session.rollback()
        return

    t = evaluate(row.status, row.consecutive_failures, result, dev.fail_threshold, dev.latency_warn_ms)

    await session.execute(
        text("INSERT INTO metrics (device_id, ts, ok, latency_ms, error) VALUES (:d, :ts, :ok, :lat, :err)"),
        {"d": dev.id, "ts": now, "ok": result.ok, "lat": result.latency_ms, "err": result.error},
    )
    await session.execute(
        text("""UPDATE devices SET status = :st, consecutive_failures = :cf, last_checked_at = :ts,
                last_latency_ms = :lat, last_error = :err WHERE id = :id"""),
        {"st": t.status, "cf": t.consecutive_failures, "ts": now,
         "lat": result.latency_ms, "err": result.error, "id": dev.id},
    )

    for kind in t.resolve:
        resolved = (await session.execute(
            text("""UPDATE incidents SET status = 'resolved', resolved_at = :ts
                    WHERE device_id = :d AND kind = :k AND status <> 'resolved'
                    RETURNING id, severity"""),
            {"ts": now, "d": dev.id, "k": kind},
        )).all()
        for inc_id, sev in resolved:
            await session.execute(_ENQUEUE, {"org_id": dev.org_id, "incident_id": inc_id,
                                             "event": "resolved", "severity": sev})

    for kind in t.open:
        sev = SEVERITY[kind]
        inc_id = (await session.execute(
            text("""INSERT INTO incidents (org_id, device_id, kind, severity, title, opened_at)
                    VALUES (:o, :d, :k, :s, :t, :ts)
                    ON CONFLICT (device_id, kind) WHERE status <> 'resolved' DO NOTHING
                    RETURNING id"""),
            {"o": dev.org_id, "d": dev.id, "k": kind, "s": sev, "ts": now,
             "t": incident_title(kind, dev.name, result, dev.latency_warn_ms)},
        )).scalar_one_or_none()
        if inc_id is not None:
            await session.execute(_ENQUEUE, {"org_id": dev.org_id, "incident_id": inc_id,
                                             "event": "opened", "severity": sev})
    await session.commit()

    if t.open or t.resolve:
        log.info("device transition", extra={"extra": {
            "device_id": str(dev.id), "status": t.status, "open": t.open, "resolve": t.resolve}})


async def run_scheduler(sessions: async_sessionmaker, batch: int, concurrency: int,
                        idle_sleep: float, stop: asyncio.Event) -> None:
    sem = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient(headers={"User-Agent": "NetGuard-Probe/1.0"}) as client:

        async def handle(dev: DueDevice) -> None:
            async with sem:
                result = await run_probe(client, dev.kind, dev.host, dev.port, dev.timeout_ms)
                try:
                    async with sessions() as s:
                        await apply_result(s, dev, result)
                except Exception:
                    log.exception("apply_result failed", extra={"extra": {"device_id": str(dev.id)}})

        while not stop.is_set():
            try:
                async with sessions() as s:
                    devices = await claim_due(s, batch)
            except Exception:
                log.exception("claim failed")
                devices = []
            if devices:
                await asyncio.gather(*(handle(d) for d in devices))
            if len(devices) < batch:  # còn việc thì quay lại ngay, hết việc thì nghỉ
                try:
                    await asyncio.wait_for(stop.wait(), idle_sleep)
                except TimeoutError:
                    pass
