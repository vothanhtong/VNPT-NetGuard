"""Tiến trình worker: chạy scheduler (probe) và notifier (gửi cảnh báo).

    python -m app.worker

Không giữ trạng thái trong bộ nhớ -> chạy bao nhiêu replica cũng được.
"""

import asyncio
import logging
import signal

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import SessionLocal, engine
from app.services.notifier import run_notifier
from app.services.scheduler import run_scheduler

log = logging.getLogger("netguard.worker")


async def main() -> None:
    s = get_settings()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    log.info("worker started", extra={"extra": {"batch": s.worker_batch, "concurrency": s.worker_concurrency}})
    await asyncio.gather(
        run_scheduler(SessionLocal, s.worker_batch, s.worker_concurrency, s.worker_idle_sleep_s, stop),
        run_notifier(SessionLocal, s.notifier_max_attempts, stop),
    )
    await engine.dispose()
    log.info("worker stopped")


if __name__ == "__main__":
    setup_logging()
    asyncio.run(main())
