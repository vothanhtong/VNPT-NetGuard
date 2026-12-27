"""Phiếu xử lý sự cố: Mới tạo → Đã giao → Đã xem → Đang xử lý → Hoàn thành → Đã đóng.

Mỗi thao tác là một transaction gồm: kiểm tra quyền + trạng thái, cập nhật phiếu, ghi lịch sử và
xếp thông báo (on_event). Hai người thao tác cùng lúc thì chỉ một người thành công.

Quyền: quản lý thấy mọi phiếu; nhân viên chỉ thấy phiếu đang giao cho mình. Phiếu của người khác
trả 404 như phiếu không tồn tại, để không lộ là có phiếu đó.
"""
import asyncio
import logging
import sqlite3
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .auth import Manager, User, one_line
from .store import Store
from .topology import DEVICE_BY_HOST, DEVICES

log = logging.getLogger("netguard.phieu")

STATUS = {"NEW": "Mới tạo", "ASSIGNED": "Đã giao", "SEEN": "Đã xem", "IN_PROGRESS": "Đang xử lý",
          "DONE": "Hoàn thành", "CLOSED": "Đã đóng"}
PRIORITIES = ("CRITICAL", "MAJOR", "MINOR", "WARNING", "INFO")
ASSIGNABLE = ("NEW", "ASSIGNED", "SEEN", "IN_PROGRESS")
ZABBIX_WAIT_S = 6
SYSTEM = {"id": None, "name": "Zabbix"}

# on_event(kết nối đang trong transaction, tên sự kiện, phiếu, id dòng lịch sử, người thao tác, thông tin thêm)
OnEvent = Callable[[sqlite3.Connection, str, dict, int, dict, dict], None]


class WoError(Exception):
    def __init__(self, status: int, detail: str | dict):
        super().__init__(detail)
        self.status, self.detail = status, detail


NOT_FOUND = "Không tìm thấy phiếu, hoặc phiếu không được giao cho bạn"

_SELECT = """
SELECT w.*, cb.name AS creator_name, ab.name AS assigner_name, a.name AS assignee_name,
       t.event_id AS event_id, t.status AS ticket_status, t.opened_at AS incident_opened_at, t.closed_at AS incident_closed_at
FROM work_orders w
JOIN users cb ON cb.id = w.created_by
LEFT JOIN users ab ON ab.id = w.assigned_by
LEFT JOIN users a ON a.id = w.assignee_id
LEFT JOIN tickets t ON t.id = w.ticket_id
"""


def incident_key(host: str, trigger: str) -> str:
    return f"{host.strip()}|{trigger.strip()}"


def _present(w: dict) -> dict:
    """Thêm các trường suy ra: nhãn trạng thái, tổng thời gian xử lý, Zabbix còn báo lỗi không."""
    w["status_label"] = STATUS[w["status"]]
    w["total_seconds"] = round(w["work_seconds"] + (time.time() - w["work_since"] if w["work_since"] else 0))
    w["zabbix_active"] = None if w["ticket_id"] is None else w["ticket_status"] == "OPEN"
    w["overdue"] = bool(w["due_at"] and w["status"] not in ("DONE", "CLOSED") and w["due_at"] < time.time())
    for k in ("work_since", "work_seconds", "incident_key"):
        w.pop(k)
    return w


class WorkOrders:
    def __init__(self, store: Store, on_event: OnEvent | None = None):
        self.store = store
        self.on_event: OnEvent = on_event or (lambda *_: None)

    # ---- đọc ----
    @staticmethod
    def _load(c: sqlite3.Connection, wid: int, user: dict | None = None) -> dict:
        r = c.execute(_SELECT + " WHERE w.id=?", (wid,)).fetchone()
        if not r or (user and user["role"] != "manager" and r["assignee_id"] != user["id"]):
            raise WoError(404, NOT_FOUND)
        return dict(r)

    def search(self, user: dict, status: str | None = None, priority: str | None = None,
             assignee_id: int | None = None, limit: int = 200, offset: int = 0) -> dict:
        mine, margs = ("1=1", []) if user["role"] == "manager" else ("w.assignee_id=?", [user["id"]])
        where, args = [mine], list(margs)
        for col, val in (("w.status", status), ("w.priority", priority), ("w.assignee_id", assignee_id)):
            if val is not None:
                where.append(f"{col}=?")
                args.append(val)
        cond = " AND ".join(where)
        rows = self.store._all(
            f"{_SELECT} WHERE {cond} ORDER BY w.status='CLOSED', w.status='DONE' AND ?='staff', "
            "CASE w.priority WHEN 'CRITICAL' THEN 0 WHEN 'MAJOR' THEN 1 WHEN 'MINOR' THEN 2 WHEN 'WARNING' THEN 3 ELSE 4 END, "
            "w.id DESC LIMIT ? OFFSET ?", (*args, user["role"], limit, offset))
        counts = dict.fromkeys(STATUS, 0)
        for r in self.store._all(f"SELECT w.status, COUNT(*) n FROM work_orders w WHERE {mine} GROUP BY w.status",
                                 tuple(margs)):
            counts[r["status"]] = r["n"]
        total = self.store._one(f"SELECT COUNT(*) n FROM work_orders w WHERE {cond}", tuple(args))["n"]
        return {"items": [_present(r) for r in rows], "counts": counts, "total": total}

    def detail(self, user: dict, wid: int) -> dict:
        """Mở phiếu. Người được giao mở lần đầu thì phiếu tự chuyển sang "Đã xem"."""
        with self.store.tx() as c:
            w = self._load(c, wid, user)
            if w["status"] == "ASSIGNED" and w["assignee_id"] == user["id"]:
                w = self._move(c, w, "SEEN", user, "seen", {"seen_at": time.time()})
            hist = [dict(r) for r in c.execute("SELECT id, at, actor_name, action, from_status, to_status, note "
                                               "FROM work_order_history WHERE wo_id=? ORDER BY id", (wid,))]
        return {**_present(w), "history": hist}

    def open_by_incident(self, keys: list[str]) -> dict[str, dict]:
        if not keys:
            return {}
        rows = self.store._all("SELECT id, code, status, assignee_id, incident_key FROM work_orders WHERE status<>'CLOSED' "
                               f"AND incident_key IN ({','.join('?' * len(keys))})", tuple(keys))
        return {r["incident_key"]: r for r in rows}

    def options(self) -> dict:
        """Dữ liệu cho form tạo/giao phiếu."""
        staff = self.store._all(
            "SELECT u.id, u.name, (SELECT COUNT(*) FROM work_orders w WHERE w.assignee_id=u.id AND "
            "w.status IN ('ASSIGNED','SEEN','IN_PROGRESS')) AS open FROM users u WHERE u.role='staff' AND u.active=1 ORDER BY u.name")
        alerts = self.store._all("SELECT id, event_id, host, trigger, level, opened_at FROM tickets WHERE status='OPEN' "
                                 "ORDER BY id DESC LIMIT 200")
        have = self.open_by_incident([incident_key(a["host"], a["trigger"]) for a in alerts])
        return {"staff": staff, "devices": [{"host": d["host"], "location": _location(d["host"])} for d in DEVICES],
                "alerts": [a for a in alerts if incident_key(a["host"], a["trigger"]) not in have]}

    # ---- ghi ----
    @staticmethod
    def _history(c: sqlite3.Connection, wid: int, actor: dict, action: str, frm: str | None, to: str | None,
                 note: str = "") -> int:
        return c.execute("INSERT INTO work_order_history(wo_id,at,actor_id,actor_name,action,from_status,to_status,note) "
                         "VALUES(?,?,?,?,?,?,?,?)",
                         (wid, time.time(), actor["id"], actor["name"], action, frm, to, note)).lastrowid

    def _move(self, c: sqlite3.Connection, w: dict, to: str, actor: dict, event: str, fields: dict,
              note: str = "", extra: dict | None = None) -> dict:
        """Chuyển trạng thái: cập nhật, ghi lịch sử, xếp thông báo (người gọi đã kiểm tra quyền + trạng thái).
        Rời "Đang xử lý" thì cộng dồn thời gian; vào "Đang xử lý" thì bắt đầu tính."""
        now = time.time()
        fields = {**fields, "status": to}
        if w["work_since"]:
            fields |= {"work_seconds": w["work_seconds"] + now - w["work_since"], "work_since": None}
        if to == "IN_PROGRESS":
            fields["work_since"] = now
        c.execute(f"UPDATE work_orders SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), w["id"]))
        hid = self._history(c, w["id"], actor, event, w["status"], to, note)
        new = self._load(c, w["id"])
        self.on_event(c, event, _present(dict(new)), hid, actor, extra or {})
        return new

    @staticmethod
    def _require(w: dict, *allowed: str) -> None:
        if w["status"] not in allowed:
            raise WoError(409, f"Phiếu đang ở trạng thái \"{STATUS[w['status']]}\", không thực hiện được thao tác này. "
                               f"Cần trạng thái: {', '.join(STATUS[s] for s in allowed)}")

    @staticmethod
    def _staff(c: sqlite3.Connection, uid: int) -> sqlite3.Row:
        u = c.execute("SELECT id, name FROM users WHERE id=? AND role='staff' AND active=1", (uid,)).fetchone()
        if not u:
            raise WoError(422, "Người xử lý phải là nhân viên đang hoạt động")
        return u

    def create(self, user: dict, d: "WoCreate") -> dict:
        due = _due(d.due_at)
        key = None
        try:
            with self.store.tx() as c:
                title, device, location, priority = one_line(d.title, 300), d.device.strip(), d.location.strip(), d.priority
                ticket_id = None
                if d.event_id:
                    t = c.execute("SELECT * FROM tickets WHERE event_id=?", (d.event_id,)).fetchone()
                    if not t:
                        raise WoError(404, "Không tìm thấy cảnh báo này")
                    if t["status"] != "OPEN":
                        raise WoError(409, "Sự cố của cảnh báo này đã kết thúc")
                    ticket_id, key = t["id"], incident_key(t["host"], t["trigger"])
                    title, device = title or t["trigger"][:300], t["host"]
                    location = location or _location(t["host"])
                    priority = priority or (t["level"] if t["level"] in PRIORITIES else "MINOR")
                if not title:
                    raise WoError(422, "Nhập tiêu đề phiếu")
                if not (device or location):
                    raise WoError(422, "Nhập thiết bị hoặc vị trí")
                wid = c.execute(
                    "INSERT INTO work_orders(code,title,description,device,location,priority,created_by,due_at,ticket_id,"
                    "incident_key,created_at) VALUES(lower(hex(randomblob(16))),?,?,?,?,?,?,?,?,?,?)",
                    (title, d.description.strip(), device, location or _location(device), priority or "MINOR", user["id"],
                     due, ticket_id, key, time.time())).lastrowid
                c.execute("UPDATE work_orders SET code=? WHERE id=?", (f"SC-{time.strftime('%Y')}-{wid:04d}", wid))
                self._history(c, wid, user, "created", None, "NEW", f"Từ cảnh báo Zabbix #{d.event_id}" if d.event_id else "")
                w = self._load(c, wid)
                if d.assignee_id:
                    w = self._assign(c, w, user, d.assignee_id, due, "")
        except sqlite3.IntegrityError:
            if dup := self.open_by_incident([key]).get(key) if key else None:
                raise WoError(409, {"code": "duplicate", "id": dup["id"],
                                    "message": f"Sự cố này đã có phiếu {dup['code']} chưa đóng"}) from None
            raise
        return _present(w)

    def _assign(self, c, w: dict, user: dict, assignee_id: int, due: float | None, note: str) -> dict:
        self._require(w, *ASSIGNABLE)
        u = self._staff(c, assignee_id)
        if u["id"] == w["assignee_id"]:
            raise WoError(409, f"{u['name']} đang là người xử lý phiếu này")
        old = w["assignee_id"]
        fields = {"assignee_id": u["id"], "assigned_by": user["id"], "assigned_at": time.time(),
                  "seen_at": None, "started_at": None, "due_at": due if due is not None else w["due_at"]}
        text = f"Giao cho {u['name']}" if not old else f"Đổi người xử lý: {w['assignee_name']} → {u['name']}"
        return self._move(c, w, "ASSIGNED", user, "reassigned" if old else "assigned", fields,
                          text + (f". {note}" if note else ""), {"old_assignee_id": old})

    def assign(self, user: dict, wid: int, assignee_id: int, due_at: float | None, note: str) -> dict:
        due = _due(due_at)
        with self.store.tx() as c:
            return _present(self._assign(c, self._load(c, wid, user), user, assignee_id, due, one_line(note, 500)))

    def _own(self, c, user: dict, wid: int) -> dict:
        w = self._load(c, wid, user)
        if w["assignee_id"] != user["id"]:      # quản lý xem được nhưng không làm thay
            raise WoError(403, "Chỉ người được giao phiếu mới cập nhật được bước này")
        return w

    def start(self, user: dict, wid: int) -> dict:
        with self.store.tx() as c:
            w = self._own(c, user, wid)
            self._require(w, "SEEN")
            return _present(self._move(c, w, "IN_PROGRESS", user, "started", {"started_at": time.time()}))

    def complete(self, user: dict, wid: int, cause: str, solution: str, note: str) -> dict:
        cause, solution, note = cause.strip(), solution.strip(), note.strip()
        with self.store.tx() as c:
            w = self._own(c, user, wid)
            self._require(w, "IN_PROGRESS")
            if not cause or not solution:
                raise WoError(422, "Phải nhập cả nguyên nhân và cách khắc phục")
            text = f"Nguyên nhân: {cause}\nCách khắc phục: {solution}" + (f"\nGhi chú: {note}" if note else "")
            return _present(self._move(c, w, "DONE", user, "completed",
                                       {"cause": cause, "solution": solution, "result_note": note, "done_at": time.time()}, text))

    def close(self, user: dict, wid: int, note: str = "") -> dict:
        with self.store.tx() as c:
            w = self._load(c, wid, user)
            self._require(w, "DONE")
            return _present(self._move(c, w, "CLOSED", user, "closed", {"closed_at": time.time()}, note))

    def reopen(self, user: dict, wid: int, reason: str) -> dict:
        reason = reason.strip()
        with self.store.tx() as c:
            w = self._load(c, wid, user)
            self._require(w, "DONE")
            if not reason:
                raise WoError(422, "Phải nhập lý do mở lại phiếu")
            return _present(self._move(c, w, "IN_PROGRESS", user, "reopened", {"done_at": None}, reason, {"reason": reason}))

    def add_note(self, wid: int, action: str, note: str) -> None:
        with self.store.tx() as c:
            self._history(c, wid, SYSTEM, action, None, None, note)

    # ---- tín hiệu từ Zabbix (pipeline gọi) ----
    def zabbix_problem(self, ticket_id: int, host: str, trigger: str) -> None:
        """Sự cố xuất hiện lại khi phiếu còn mở: gắn phiếu với cảnh báo mới, không tạo phiếu thứ hai."""
        self._zabbix("zabbix_problem", "incident_key=? AND status<>'CLOSED' AND ticket_id<>?",
                     (incident_key(host, trigger), ticket_id), "Zabbix báo sự cố xuất hiện lại", ticket_id)

    def zabbix_resolved(self, ticket_id: int) -> None:
        self._zabbix("zabbix_resolved", "ticket_id=? AND status<>'CLOSED'", (ticket_id,), "Zabbix báo sự cố đã được khắc phục")

    def _zabbix(self, event: str, cond: str, args: tuple, note: str, relink: int | None = None) -> None:
        with self.store.tx() as c:
            if not (r := c.execute(f"SELECT id FROM work_orders WHERE {cond}", args).fetchone()):
                return
            if relink:
                c.execute("UPDATE work_orders SET ticket_id=? WHERE id=?", (relink, r["id"]))
            hid = self._history(c, r["id"], SYSTEM, event, None, None, note)
            self.on_event(c, event, _present(self._load(c, r["id"])), hid, SYSTEM, {})


def _location(host: str) -> str:
    d = DEVICE_BY_HOST.get(host)
    return f"{d['site']} – {d['address']}" if d else ""


def _due(due: float | None) -> float | None:
    if due is not None and due <= time.time():
        raise WoError(422, "Hạn xử lý phải ở tương lai")
    return due


# ── Route ──
Wid = Annotated[int, Path(ge=1, le=2**53)]
UserId = Annotated[int, Field(ge=1, le=2**53)]


def error_response(_: Request, exc: WoError) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status)


class WoCreate(BaseModel):
    title: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=5000)
    device: str = Field(default="", max_length=120)
    location: str = Field(default="", max_length=300)
    priority: Literal["CRITICAL", "MAJOR", "MINOR", "WARNING", "INFO"] | None = None
    assignee_id: UserId | None = None
    due_at: float | None = Field(default=None, lt=4102444800)
    event_id: str | None = Field(default=None, max_length=64)


class AssignIn(BaseModel):
    assignee_id: UserId
    due_at: float | None = Field(default=None, lt=4102444800)
    note: str = Field(default="", max_length=500)


class CompleteIn(BaseModel):
    cause: str = Field(default="", max_length=3000)
    solution: str = Field(default="", max_length=3000)
    note: str = Field(default="", max_length=3000)


class CloseIn(BaseModel):
    confirm_active: bool = False    # đã đọc cảnh báo "Zabbix vẫn báo lỗi" và vẫn muốn đóng


class ReopenIn(BaseModel):
    reason: str = Field(default="", max_length=2000)


def _wo(request: Request) -> WorkOrders:
    return request.app.state.svc.work_orders


async def _wake_mailer(request: Request):
    """Sau mỗi thao tác ghi thành công, gửi thư ngay thay vì chờ chu kỳ quét."""
    yield
    if request.method == "POST":
        request.app.state.svc.mailer.wake()


router = APIRouter(prefix="/api/work-orders", dependencies=[Depends(_wake_mailer)])


@router.get("")
def list_work_orders(request: Request, user: User,
                     status: Literal["NEW", "ASSIGNED", "SEEN", "IN_PROGRESS", "DONE", "CLOSED"] | None = None,
                     priority: Literal["CRITICAL", "MAJOR", "MINOR", "WARNING", "INFO"] | None = None,
                     assignee_id: UserId | None = None, limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0, le=2**53)):
    return _wo(request).search(user, status, priority, assignee_id, limit, offset)


@router.get("/options")
def options(request: Request, _: Manager):
    return _wo(request).options()


@router.post("", status_code=201)
def create(req: WoCreate, request: Request, user: Manager):
    return _wo(request).create(user, req)


@router.get("/{wid}")
def detail(wid: Wid, request: Request, user: User):
    d = _wo(request).detail(user, wid)
    if user["role"] == "manager":
        d["mails"] = request.app.state.svc.mailer.list(wo_id=wid)
    return d


@router.post("/{wid}/assign")
def assign(wid: Wid, req: AssignIn, request: Request, user: Manager):
    return _wo(request).assign(user, wid, req.assignee_id, req.due_at, req.note)


@router.post("/{wid}/start")
async def start(wid: Wid, request: Request, user: User):
    w = _wo(request).start(user, wid)
    return {**w, "warning": await _ack_in_zabbix(request.app.state.svc, w, user)}


async def _ack_in_zabbix(svc, w: dict, user: dict) -> str | None:
    """Xác nhận sự cố trong Zabbix để dừng leo thang. Zabbix lỗi thì phiếu vẫn giữ trạng thái mới;
    trả về câu cảnh báo để hiện trên giao diện."""
    if not w["zabbix_active"] or not svc.store.set_ack(w["event_id"], user["name"]):
        return None     # sự cố đã hết, hoặc đã có người xác nhận
    try:
        await asyncio.wait_for(svc.noc.acknowledge(w["event_id"], f"Đang xử lý – {user['name']} (phiếu {w['code']})"),
                               ZABBIX_WAIT_S)
        return None
    except Exception as exc:  # noqa: BLE001
        svc.store.clear_ack(w["event_id"], user["name"])
        log.error("phiếu %s: không xác nhận được event %s trong Zabbix: %s", w["code"], w["event_id"],
                  exc or type(exc).__name__)
        svc.work_orders.add_note(w["id"], "zabbix_error", "Không xác nhận được sự cố trong Zabbix, leo thang chưa dừng")
        return ("Phiếu đã chuyển sang Đang xử lý, nhưng chưa xác nhận được sự cố trong Zabbix nên cảnh báo leo thang "
                "vẫn có thể được gửi. Hãy bấm \"Đang khắc phục sự cố\" trên NOC Dashboard khi Zabbix hoạt động lại.")


@router.post("/{wid}/complete")
def complete(wid: Wid, req: CompleteIn, request: Request, user: User):
    return _wo(request).complete(user, wid, req.cause, req.solution, req.note)


ActiveProblems = Callable[[list[str]], Awaitable[set[str]]]


async def _still_active(active_problems: ActiveProblems | None, w: dict) -> str | None:
    """Câu cảnh báo nếu Zabbix còn báo lỗi (hỏi trực tiếp, vì tin khắc phục có thể chưa tới gateway)."""
    if not w["zabbix_active"]:
        return None
    if active_problems:
        try:
            if w["event_id"] not in await asyncio.wait_for(active_problems([w["event_id"]]), ZABBIX_WAIT_S):
                return None
        except Exception as exc:  # noqa: BLE001
            log.warning("phiếu %s: không hỏi được Zabbix: %s", w["code"], exc or type(exc).__name__)
            return "Không kiểm tra được với Zabbix; lần cuối Zabbix vẫn báo sự cố này chưa khắc phục."
    return "Zabbix vẫn đang báo sự cố này CHƯA được khắc phục."


@router.post("/{wid}/close")
async def close(wid: Wid, req: CloseIn, request: Request, user: Manager):
    svc, wos, note = request.app.state.svc, _wo(request), ""
    w = wos.detail(user, wid)
    wos._require(w, "DONE")
    if warn := await _still_active(svc.pipeline.active_problems if svc.pipeline else None, w):
        if not req.confirm_active:
            raise WoError(409, {"code": "zabbix_active", "message": warn})
        note = f"Đóng phiếu dù đã được cảnh báo: {warn}"
    return wos.close(user, wid, note)


@router.post("/{wid}/reopen")
def reopen(wid: Wid, req: ReopenIn, request: Request, user: Manager):
    return _wo(request).reopen(user, wid, req.reason)
