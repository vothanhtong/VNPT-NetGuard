"""Hàng đợi email: gửi nền, tự gửi lại khi lỗi, mỗi sự kiện + người nhận chỉ một thư.

Hai nguồn đưa thư vào hàng đợi:
- Phiếu xử lý (notify.py): ghi cùng transaction với thao tác, nên SMTP lỗi không ảnh hưởng phiếu.
- Cảnh báo Zabbix (pipeline.py): gửi ngay như trước; chỉ khi gửi lỗi mới vào hàng đợi để thử lại.

Gateway bị tắt đúng lúc đang gửi thì không biết thư đã đi hay chưa: thư được đánh dấu "failed" kèm
lý do để quản lý quyết định gửi lại, thay vì tự gửi lại và có thể gửi trùng.
"""
import asyncio
import hashlib
import logging
import sqlite3
import time

from fastapi import APIRouter, HTTPException, Request

from .auth import Manager
from .channels import email as email_channel
from .security import redact
from .store import Store

log = logging.getLogger("netguard.mail")

MAX_ATTEMPTS = 8
POLL_S = 5


def backoff(attempts: int) -> float:
    return min(30 * 2 ** (attempts - 1), 3600)      # 30 giây, 1, 2, 4... phút, tối đa 1 giờ


def enqueue(c: sqlite3.Connection, event_key: str, to_addr: str, event: str, subject: str, body: str, *,
            user_id: int | None = None, wo_id: int | None = None, ticket_id: int | None = None,
            event_row: int | None = None, attempts: int = 0, error: str | None = None, delay: float = 0) -> None:
    now = time.time()
    c.execute("INSERT OR IGNORE INTO mail_outbox(event_key,to_addr,user_id,wo_id,ticket_id,event_row,event,subject,body,"
              "attempts,next_attempt_at,last_error,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (event_key, to_addr, user_id, wo_id, ticket_id, event_row, event, subject, body, attempts,
               now + delay, redact(error)[:500] if error else None, now))


# Người nhận đã bị khoá, hoặc phiếu đã chuyển cho nhân viên khác trước khi thư kịp gửi
_STALE = """SELECT 1 FROM mail_outbox m JOIN users u ON u.id=m.user_id LEFT JOIN work_orders w ON w.id=m.wo_id
            WHERE m.id=? AND (u.active=0 OR (u.role='staff' AND w.assignee_id IS NOT u.id))"""


class Mailer:
    def __init__(self, store: Store):
        self.store = store
        self._wake = asyncio.Event()
        self._stop = False

    # ---- hàng đợi ----
    def recover(self) -> None:
        """Gọi một lần lúc khởi động."""
        n = self.store._exec("UPDATE mail_outbox SET status='failed', last_error=? WHERE status='sending'",
                             ("Gateway dừng khi đang gửi, không rõ thư đã đi chưa. Kiểm tra với người nhận rồi hãy gửi lại.",)).rowcount
        if n:
            log.error("%d thư đang gửi dở khi gateway dừng lần trước: cần kiểm tra và gửi lại bằng tay", n)

    def wake(self) -> None:
        self._wake.set()

    def _due(self, ticket_id: int | None = None) -> list[dict]:
        """Thư đến hạn, cũ trước. Thư cảnh báo cùng một sự cố phải đi đúng thứ tự (SỰ CỐ trước ĐÃ KHẮC PHỤC)."""
        cond, args = ("m.ticket_id=? AND m.wo_id IS NULL", (ticket_id,)) if ticket_id else ("m.next_attempt_at<=?", (time.time(),))
        return self.store._all(
            f"SELECT m.* FROM mail_outbox m WHERE m.status='pending' AND {cond} AND (m.wo_id IS NOT NULL OR m.ticket_id IS NULL "
            "OR NOT EXISTS (SELECT 1 FROM mail_outbox o WHERE o.ticket_id=m.ticket_id AND o.wo_id IS NULL AND o.id<m.id "
            "AND o.status IN ('pending','sending'))) ORDER BY m.id LIMIT 50", args)

    def blocked(self, ticket_id: int | None) -> bool:
        """Sự cố này còn thư cũ chưa gửi xong: thư mới phải xếp sau."""
        return bool(ticket_id and self.store._one(
            "SELECT 1 FROM mail_outbox WHERE ticket_id=? AND wo_id IS NULL AND status IN ('pending','sending')", (ticket_id,)))

    def tried_alert(self, ticket_id: int | None) -> bool:
        """Đã từng xếp thư SỰ CỐ của phiếu này (dù chưa gửi được): khi khắc phục vẫn phải báo."""
        return bool(ticket_id and self.store._one(
            "SELECT 1 FROM mail_outbox WHERE ticket_id=? AND event='alert'", (ticket_id,)))

    def enqueue_alert(self, event_key: str, event: str, subject: str, body: str, ticket_id: int | None,
                      event_row: int | None = None, error: str | None = None) -> None:
        to = ", ".join(email_channel.recipients(self.store.recipient_emails()))
        with self.store.tx() as c:
            # Đã lỗi một lần thì tính là lần gửi thứ nhất; chỉ xếp sau thư cũ thì gửi ngay khi tới lượt
            enqueue(c, event_key, to, event, subject, body, ticket_id=ticket_id, event_row=event_row,
                    attempts=1 if error else 0, error=error, delay=backoff(1) if error else 0)
        self.wake()

    # ---- gửi ----
    async def _send(self, m: dict) -> bool:
        if self.store._exec("UPDATE mail_outbox SET status='sending', attempts=attempts+1 WHERE id=? AND status='pending'",
                            (m["id"],)).rowcount == 0:
            return False        # nơi khác vừa nhận gửi thư này
        if m["user_id"] and self.store._one(_STALE, (m["id"],)):
            self.store._exec("UPDATE mail_outbox SET status='cancelled', last_error=? WHERE id=?",
                             ("Người nhận bị khoá hoặc không còn phụ trách phiếu", m["id"]))
            return False
        n = m["attempts"] + 1
        mid = hashlib.sha256(f"{m['event_key']}|{m['to_addr']}|{m['created_at']}".encode()).hexdigest()[:32]
        try:
            status, detail = await email_channel.send_to(m["subject"], m["body"], m["to_addr"].split(", "),
                                                         f"<{mid}@netguard>")
        except Exception as exc:  # noqa: BLE001 – mọi lỗi SMTP đều dẫn tới gửi lại
            status, detail = "failed", repr(exc)
        if status == "ok":
            self.store._exec("UPDATE mail_outbox SET status='sent', sent_at=?, last_error=NULL WHERE id=?", (time.time(), m["id"]))
            log.info("thư %d (%s) đã gửi, lần %d", m["id"], m["event_key"], n)
            if m["event_row"]:
                self.store.add_delivery(m["event_row"], "email", "ok", f"gửi lại lần {n}: {detail}")
                if m["event"] == "alert":
                    self.store.mark_notified(m["ticket_id"])
            return True
        give_up = n >= MAX_ATTEMPTS or status == "skipped"      # skipped: chưa cấu hình SMTP, thử lại cũng vô ích
        self.store._exec("UPDATE mail_outbox SET status=?, last_error=?, next_attempt_at=? WHERE id=?",
                         ("failed" if give_up else "pending", redact(detail)[:500], time.time() + backoff(n), m["id"]))
        log.error("thư %d (%s) gửi lỗi lần %d/%d%s: %s", m["id"], m["event_key"], n, MAX_ATTEMPTS,
                  ", ngừng gửi" if give_up else f", thử lại sau {backoff(n):.0f} giây", detail)
        return False

    async def flush(self, ticket_id: int | None = None) -> int:
        """Gửi các thư đến hạn (hoặc mọi thư đang chờ của một sự cố). Trả về số thư gửi được."""
        sent = 0
        while due := self._due(ticket_id):
            ok = 0
            for m in due:
                ok += await self._send(m)
            sent += ok
            if not ok:
                break
        return sent

    async def run(self) -> None:
        while not self._stop:
            self._wake.clear()
            try:
                await self.flush()
            except Exception:
                log.exception("vòng gửi thư lỗi")
            try:
                await asyncio.wait_for(self._wake.wait(), POLL_S)
            except TimeoutError:
                pass

    def stop(self) -> None:
        self._stop = True
        self.wake()

    # ---- quản lý xem và gửi lại ----
    def list(self, wo_id: int | None = None, status: str | None = None, limit: int = 100) -> list[dict]:
        where, args = ["1=1"], []
        for col, v in (("wo_id", wo_id), ("status", status)):
            if v is not None:
                where.append(f"{col}=?")
                args.append(v)
        return self.store._all("SELECT id, wo_id, ticket_id, event, to_addr, subject, status, attempts, last_error, created_at, "
                               f"sent_at, next_attempt_at FROM mail_outbox WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
                               (*args, limit))

    def retry(self, mail_id: int) -> bool:
        """Chỉ thư chưa gửi được: thư đã gửi không bao giờ gửi lần hai."""
        ok = self.store._exec("UPDATE mail_outbox SET status='pending', attempts=0, next_attempt_at=? WHERE id=? "
                              "AND status IN ('failed','pending')", (time.time(), mail_id)).rowcount > 0
        self.wake()
        return ok


router = APIRouter(prefix="/api/mail")


@router.get("")
def list_mail(request: Request, _: Manager, status: str | None = None):
    return request.app.state.svc.mailer.list(status=status)


@router.post("/{mail_id}/retry")
async def retry(mail_id: int, request: Request, _: Manager):
    if not request.app.state.svc.mailer.retry(mail_id):
        raise HTTPException(status_code=409, detail="Thư này đã gửi, đang gửi, đã huỷ hoặc không tồn tại")
    return {"ok": True}
