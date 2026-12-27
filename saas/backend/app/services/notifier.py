"""Gửi thông báo từ outbox (bảng notifications), at-least-once, retry backoff mũ.

Cùng cơ chế claim bằng SKIP LOCKED như scheduler: bản ghi được "thuê" bằng cách
đẩy next_attempt_at lên 2 phút; nếu worker chết khi đang gửi, bản ghi tự được
nhặt lại sau 2 phút.
"""

import asyncio
import logging
from dataclasses import dataclass

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import redact
from app.services.channels import SENDERS, Message

log = logging.getLogger("netguard.notifier")

_CLAIM = text("""
    WITH due AS (
        SELECT id FROM notifications
        WHERE status = 'pending' AND next_attempt_at <= now()
        ORDER BY next_attempt_at
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    UPDATE notifications n
    SET next_attempt_at = now() + interval '2 minutes', attempts = n.attempts + 1
    FROM due WHERE n.id = due.id
    RETURNING n.id, n.event, n.attempts, n.org_id, n.incident_id, n.channel_id
""")

_DETAILS = text("""
    SELECT c.kind, c.config, c.enabled,
           i.severity, i.title, d.name AS device
    FROM channels c
    LEFT JOIN incidents i ON i.id = :incident_id
    LEFT JOIN devices d ON d.id = i.device_id
    WHERE c.id = :channel_id
""")


@dataclass(frozen=True)
class Job:
    id: int
    event: str
    attempts: int
    org_id: object
    incident_id: object
    channel_id: object


def backoff_seconds(attempts: int) -> int:
    return min(30 * 2 ** (attempts - 1), 3600)  # 30s, 60s, 120s ... tối đa 1h


async def claim(session: AsyncSession, batch: int) -> list[Job]:
    rows = (await session.execute(_CLAIM, {"batch": batch})).all()
    await session.commit()
    return [Job(*r) for r in rows]


async def deliver(session: AsyncSession, client: httpx.AsyncClient, job: Job, max_attempts: int) -> bool:
    d = (await session.execute(_DETAILS, {"incident_id": job.incident_id, "channel_id": job.channel_id})).first()
    error: str | None = None
    if d is None or not d.enabled:
        error = "kênh đã bị tắt hoặc xoá"
    else:
        msg = Message(
            event=job.event,
            severity=d.severity or "warning",
            title=d.title or "Tin nhắn thử từ VNPT-NetGuard",
            device=d.device or "-",
            incident_id=str(job.incident_id) if job.incident_id else None,
            org_id=str(job.org_id),
        )
        try:
            await SENDERS[d.kind](client, d.config, msg)
        except Exception as e:  # noqa: BLE001 — mọi lỗi kênh đều dẫn tới retry
            error = redact(f"{type(e).__name__}: {e}")[:500]

    if error is None:
        await session.execute(
            text("UPDATE notifications SET status='sent', sent_at=now(), last_error=NULL WHERE id=:id"),
            {"id": job.id},
        )
    else:
        give_up = job.attempts >= max_attempts or d is None or not d.enabled
        await session.execute(
            text("""UPDATE notifications SET status = :st, last_error = :err,
                    next_attempt_at = now() + make_interval(secs => :delay) WHERE id = :id"""),
            {"st": "failed" if give_up else "pending", "err": error,
             "delay": backoff_seconds(job.attempts), "id": job.id},
        )
        log.warning("notification failed", extra={"extra": {
            "notification_id": job.id, "attempts": job.attempts, "error": error, "gave_up": give_up}})
    await session.commit()
    return error is None


async def run_notifier(sessions: async_sessionmaker, max_attempts: int, stop: asyncio.Event,
                       batch: int = 50, idle_sleep: float = 1.0) -> None:
    async with httpx.AsyncClient(headers={"User-Agent": "NetGuard-Notifier/1.0"}) as client:
        while not stop.is_set():
            jobs: list[Job] = []
            try:
                async with sessions() as s:
                    jobs = await claim(s, batch)

                async def one(job: Job) -> None:
                    async with sessions() as s:
                        await deliver(s, client, job, max_attempts)

                await asyncio.gather(*(one(j) for j in jobs), return_exceptions=True)
            except Exception:
                log.exception("notifier loop error")
            if len(jobs) < batch:
                try:
                    await asyncio.wait_for(stop.wait(), idle_sleep)
                except TimeoutError:
                    pass
