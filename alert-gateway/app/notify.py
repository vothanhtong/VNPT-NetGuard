"""Ai được báo gì khi phiếu xử lý thay đổi: chuông trong hệ thống + email.

Chạy bên trong transaction của thao tác (xem WorkOrders.on_event): phiếu, thông báo và thư chờ gửi
cùng được ghi hoặc cùng không. Khoá chống trùng là id dòng lịch sử của thao tác đó.
"""
import sqlite3
import time

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from . import formatter
from .auth import User
from .mailer import enqueue
from .store import Store

# sự kiện -> nhóm nhận chuông, nhóm nhận email
RULES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "assigned": (("staff", "manager"), ("staff", "manager")),
    "reassigned": (("staff", "manager", "old_staff"), ("staff", "manager")),
    "seen": (("manager",), ()),
    "completed": (("manager", "staff"), ("manager", "staff")),
    "reopened": (("staff",), ("staff",)),
    "closed": (("staff",), ("staff",)),
    "zabbix_resolved": (("manager", "staff"), ()),
    "zabbix_problem": (("manager", "staff"), ()),
}


def _people(c: sqlite3.Connection, group: str, w: dict, extra: dict) -> list[dict]:
    sel = "SELECT id, name, email FROM users WHERE active=1 AND "
    if group == "manager":
        # Người giao phiếu (chưa giao: người tạo). Bị khoá hoặc không còn là quản lý -> mọi quản lý còn hoạt động
        rows = c.execute(sel + "role='manager' AND id=?", (w["assigned_by"] or w["created_by"],)).fetchall() \
            or c.execute(sel + "role='manager' ORDER BY id").fetchall()
    else:
        rows = c.execute(sel + "id=?", (w["assignee_id"] if group == "staff" else extra.get("old_assignee_id"),)).fetchall()
    return [dict(r) for r in rows]


def _text(event: str, group: str, w: dict, actor: dict) -> str:
    code, who = w["code"], w["assignee_name"]
    still = " Lưu ý: Zabbix vẫn báo sự cố chưa khắc phục." if w["zabbix_active"] else ""
    if group == "old_staff":
        return f"Phiếu {code} đã được chuyển cho người khác, bạn không cần xử lý nữa"
    return {
        "assigned": f"Bạn được giao phiếu {code}: {w['title']}" if group == "staff" else f"Đã giao phiếu {code} cho {who}",
        "reassigned": f"Bạn được giao phiếu {code}: {w['title']}" if group == "staff" else f"Phiếu {code} đã chuyển cho {who}",
        "seen": f"{who} đã xem phiếu {code}",
        "completed": f"Bạn đã báo hoàn thành phiếu {code}, chờ quản lý kiểm tra" if group == "staff"
                     else f"{who} báo hoàn thành phiếu {code}, cần kiểm tra và đóng phiếu.{still}",
        "reopened": f"{actor['name']} mở lại phiếu {code}, cần xử lý tiếp",
        "closed": f"Phiếu {code} đã được đóng",
        "zabbix_resolved": f"Zabbix báo sự cố của phiếu {code} đã được khắc phục",
        "zabbix_problem": f"Zabbix báo sự cố của phiếu {code} xuất hiện lại",
    }[event]


def on_event(c: sqlite3.Connection, event: str, w: dict, history_id: int, actor: dict, extra: dict) -> None:
    if event not in RULES:
        return
    bell, mail = RULES[event]
    now = time.time()
    for group in bell:
        for u in _people(c, group, w, extra):
            c.execute("INSERT INTO notifications(user_id,wo_id,event,text,created_at) VALUES(?,?,?,?,?)",
                      (u["id"], w["id"], event, _text(event, group, w, actor), now))
    for group in mail:
        for u in _people(c, group, w, extra):
            subject, body = formatter.work_order_email(event, group, w, u["name"], actor["name"], now, extra)
            enqueue(c, f"wo:{history_id}", u["email"], event, subject, body, user_id=u["id"], wo_id=w["id"])


# ── Chuông ──
router = APIRouter(prefix="/api/notifications")


class ReadIn(BaseModel):
    id: int | None = Field(default=None, ge=1, le=2**53)      # trống = đánh dấu tất cả


def _unread(store: Store, uid: int) -> int:
    return store._one("SELECT COUNT(*) n FROM notifications WHERE user_id=? AND read_at IS NULL", (uid,))["n"]


@router.get("")
def list_notifications(request: Request, user: User, limit: int = Query(30, ge=1, le=200)):
    store = request.app.state.svc.store
    return {"unread": _unread(store, user["id"]),
            "items": store._all("SELECT id, wo_id, event, text, created_at, read_at FROM notifications WHERE user_id=? "
                                "ORDER BY id DESC LIMIT ?", (user["id"], limit))}


@router.post("/read")
def mark_read(req: ReadIn, request: Request, user: User):
    store = request.app.state.svc.store
    cond, args = (" AND id=?", (req.id,)) if req.id else ("", ())
    store._exec(f"UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL{cond}", (time.time(), user["id"], *args))
    return {"unread": _unread(store, user["id"])}
