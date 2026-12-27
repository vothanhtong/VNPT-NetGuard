"""NetGuard Alert Gateway – nhận webhook từ Zabbix, phân kênh theo mức độ,
chống nhiễu, tạo phiếu sự cố và gửi Telegram / Email / SMS.

File này chỉ nối các thành phần và khai báo HTTP route:
    pipeline.py  xử lý cảnh báo      store.py   SQLite
    noc.py       dữ liệu dashboard   views.py   trang /alerts
    auth.py      tài khoản, phân quyền   workorders.py  phiếu xử lý sự cố
    notify.py    ai được báo gì      mailer.py  hàng đợi email, gửi lại khi lỗi
    channels/    Telegram/Email/SMS  ports.py   cổng & phạm vi ảnh hưởng

Chạy đúng 1 process (uvicorn không --workers): bộ đếm storm, cache NOC và
trạng thái "đang gửi" nằm trong RAM; SQLite cũng chỉ có 1 người ghi.
"""
import asyncio
import hmac
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import auth, channels, formatter, mailer, notify, views, workorders
from .auth import Accounts, Manager, OptionalUser, User, one_line, valid_email
from .channels import email as email_channel
from .config import routing, settings
from .demo import Demo, DemoError
from .mailer import Mailer
from .models import ZabbixAlert
from .noc import NocService, ZabbixClient
from .pipeline import Pipeline
from .security import Guard, setup_logging
from .store import Store
from .workorders import WoError, WorkOrders, incident_key

setup_logging()
log = logging.getLogger("netguard")

STATIC = Path(__file__).parent / "static"
INBOX_RETENTION_S = 7 * 86400
MAX_LIMIT = 10_000
# Giá trị mẫu trong .env.example: ai có repo đều biết, không được dùng làm bí mật
EXAMPLE_TOKEN = "doi-chuoi-bi-mat-nay"


@dataclass
class Services:
    store: Store
    pipeline: Pipeline
    noc: NocService
    tasks: set[asyncio.Task]
    demo: Demo | None = None
    accounts: Accounts | None = None
    work_orders: WorkOrders | None = None
    mailer: Mailer | None = None

    def __post_init__(self) -> None:
        self.accounts = self.accounts or Accounts(self.store)
        self.work_orders = self.work_orders or WorkOrders(self.store, notify.on_event)
        self.mailer = self.mailer or Mailer(self.store)

    async def handle(self, inbox_id: int, a: ZabbixAlert, received_at: float) -> None:
        """Xử lý một webhook đã lưu trong inbox, rồi đánh dấu xong.
        Lỗi lập trình cũng đánh dấu xong (đã ghi log) để không phát lại mãi một bản tin hỏng."""
        try:
            await self.pipeline.process(a, received_at)
        except Exception:
            log.exception("event=%s xử lý lỗi", a.event_id)
        finally:
            self.store.inbox_done(inbox_id)

    def replay_inbox(self) -> int:
        """Webhook đã nhận (đã trả 200 cho Zabbix) nhưng gateway dừng trước khi xử lý xong."""
        pending = self.store.inbox_pending()
        for row in pending:
            try:
                a = ZabbixAlert.model_validate(row["payload"])
            except ValidationError as exc:      # bản tin hỏng không được chặn gateway khởi động
                log.error("inbox %d không hợp lệ, bỏ qua: %s", row["id"], exc)
                self.store.inbox_done(row["id"])
                continue
            task = asyncio.create_task(self.handle(row["id"], a, row["received_at"]))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        return len(pending)


@asynccontextmanager
async def lifespan(app: FastAPI):
    http = httpx.AsyncClient(timeout=15)
    store = Store(settings.db_path)
    zbx = ZabbixClient(http, settings.zbx_url, settings.zbx_user, settings.zbx_password)
    work_orders, mail = WorkOrders(store, notify.on_event), Mailer(store)
    pipeline = Pipeline(store, routing, http, active_problems=zbx.active_problems, work_orders=work_orders, mailer=mail)
    noc = NocService(zbx, settings.noc_cache_seconds)
    svc = app.state.svc = Services(store, pipeline, noc, set(), Demo(http, noc, settings.demo_token),
                                   work_orders=work_orders, mailer=mail)
    mail.recover()
    mail_task = asyncio.create_task(mail.run())
    store.inbox_prune(time.time() - INBOX_RETENTION_S)
    if n := svc.replay_inbox():
        log.warning("phát lại %d cảnh báo chưa xử lý xong từ lần chạy trước", n)
    if not _token_configured():
        log.error("GATEWAY_TOKEN trống hoặc là giá trị mẫu: /webhook/zabbix từ chối MỌI cảnh báo. "
                  "Đặt token trong .env, khởi động lại gateway rồi chạy `make bootstrap`")
    if not any(u["role"] == "manager" and u["active"] for u in svc.accounts.list()):
        log.warning("chưa có tài khoản quản lý: tạo bằng `make create-manager`")
    if (urlsplit(settings.app_base_url).hostname or "") not in settings.allowed_hosts and "*" not in settings.allowed_hosts:
        log.warning("APP_BASE_URL=%s nhưng tên máy này không có trong GATEWAY_ALLOWED_HOSTS: "
                    "link trong email sẽ không mở được", settings.app_base_url)
    yield
    if svc.tasks:
        await asyncio.wait(svc.tasks, timeout=10)
    mail.stop()     # chờ thư đang gửi xong, để không rơi vào tình trạng "không rõ đã gửi chưa"
    await asyncio.wait([mail_task], timeout=20)
    await http.aclose()


app = FastAPI(title="VNPT-NetGuard Alert Gateway", lifespan=lifespan)
app.add_middleware(Guard, allowed_hosts=settings.allowed_hosts,
                   user=settings.noc_user, password=settings.noc_password)
app.include_router(auth.router)
app.include_router(workorders.router)
app.include_router(notify.router)
app.include_router(mailer.router)
app.add_exception_handler(WoError, workorders.error_response)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def _services(request: Request) -> Services:
    return request.app.state.svc


Svc = Annotated[Services, Depends(_services)]


def _token_configured() -> bool:
    return settings.gateway_token not in ("", EXAMPLE_TOKEN)


def _token_ok(given: str | None) -> bool:
    return hmac.compare_digest((given or "").encode(), settings.gateway_token.encode())


@app.post("/webhook/zabbix")
async def webhook(a: ZabbixAlert, bg: BackgroundTasks, svc: Svc,
                  x_netguard_token: str | None = Header(default=None)):
    if not _token_configured():
        raise HTTPException(status_code=503, detail="GATEWAY_TOKEN chưa được cấu hình trên gateway")
    if not _token_ok(x_netguard_token):
        raise HTTPException(status_code=401, detail="invalid token")
    received_at = time.time()
    # Lưu trước khi trả 200: Zabbix coi 200 là đã giao, sẽ không gửi lại
    inbox_id = svc.store.inbox_add(a.model_dump(), received_at)
    bg.add_task(svc.handle, inbox_id, a, received_at)
    return {"accepted": True, "event_id": a.event_id}


@app.get("/health")
def health():
    return {"status": "ok"}


def _hide_recipients(events: list[dict], user: dict | None) -> list[dict]:
    """`detail` của mỗi lần gửi chứa email/số điện thoại người nhận: chỉ quản lý được xem."""
    if not (user and user["role"] == "manager"):
        for e in events:
            for d in e["deliveries"]:
                d["detail"] = ""
    return events


@app.get("/api/events")
def events(svc: Svc, user: OptionalUser, since: float = 0, host: str | None = None, status: str | None = None,
           limit: int = Query(100, ge=1, le=MAX_LIMIT)):
    return _hide_recipients(svc.store.list_events(since, host, status, limit), user)


@app.get("/api/tickets")
def tickets(svc: Svc, status: str | None = None, limit: int = Query(100, ge=1, le=MAX_LIMIT)):
    return svc.store.list_tickets(status, limit)


@app.get("/api/stats")
def stats(svc: Svc):
    return svc.store.stats()


@app.get("/api/noc")
async def noc_data(svc: Svc, user: OptionalUser):
    """Dữ liệu cho NOC Dashboard: trạng thái Zabbix + nhật ký cảnh báo đã gửi. Xem tự do,
    nên không được chứa email/số điện thoại (trừ khi quản lý đã đăng nhập)."""
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    data: dict = {"zabbix_error": None}
    try:
        data.update(await svc.noc.snapshot())
    except Exception as exc:  # noqa: BLE001
        data["zabbix_error"] = str(exc)
    if data.get("problems"):
        # Bản chụp Zabbix dùng chung giữa các request: tạo list mới, không sửa tại chỗ
        tk = svc.store.tickets_by_events([p["eventid"] for p in data["problems"] if p.get("eventid")])
        data["problems"] = [{**p, "ack_by": (tk.get(p.get("eventid")) or {}).get("ack_by")}
                            for p in data["problems"]]
        if user:    # phiếu xử lý: quản lý thấy mọi phiếu, nhân viên chỉ thấy phiếu của mình
            keys = [incident_key(p["host"], p["name"]) for p in data["problems"]]
            wos = svc.work_orders.open_by_incident(keys)
            for p, k in zip(data["problems"], keys):
                if (w := wos.get(k)) and (user["role"] == "manager" or w["assignee_id"] == user["id"]):
                    p["wo"] = {"id": w["id"], "code": w["code"], "status": workorders.STATUS[w["status"]]}
    if user and user["role"] == "manager":
        data["recipients"] = email_channel.recipients(svc.store.recipient_emails())
    data["alerts"] = _hide_recipients(svc.store.list_events(limit=25), user)
    data["channels_today"] = svc.store.channel_counts(midnight)
    data["channels_config"] = channels.status()
    data["stats"] = svc.store.stats()
    return data


class ActionRequest(BaseModel):
    eventid: str = Field(min_length=1, max_length=64, pattern=r"^[\w.-]+$")
    message: str = Field(default="", max_length=2000)


def _check_incident_owner(svc: Services, ticket: dict | None, user: dict) -> None:
    """Sự cố đã giao phiếu cho người khác thì nhân viên không xử lý thay trên dashboard."""
    if not ticket or user["role"] == "manager":
        return
    key = incident_key(ticket["host"], ticket["trigger"])
    wo = svc.work_orders.open_by_incident([key]).get(key)
    if wo and wo["assignee_id"] and wo["assignee_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Sự cố này đã được giao cho nhân viên khác")


@app.post("/api/ack")
async def ack(req: ActionRequest, user: User, svc: Svc, bg: BackgroundTasks):
    """Kỹ thuật viên bấm "Đang khắc phục sự cố" -> ACK trong Zabbix (dừng leo thang SMS
    trưởng ca) -> ghi tên người xử lý vào phiếu -> email "ĐANG KHẮC PHỤC" cho mọi người nhận.
    Tên lấy từ tài khoản đăng nhập. Chỉ người bấm đầu tiên được ghi nhận."""
    by, note = user["name"], one_line(req.message, 500)
    ticket = svc.store.get_ticket(req.eventid)
    _check_incident_owner(svc, ticket, user)
    if ticket and not svc.store.set_ack(req.eventid, by):
        now = svc.store.get_ticket(req.eventid)
        raise HTTPException(status_code=409, detail="Sự cố này đã đóng" if now["status"] != "OPEN"
                            else f"{now['ack_by']} đã nhận xử lý sự cố này")
    try:
        result = await svc.noc.acknowledge(req.eventid, f"Đang khắc phục – {by}" + (f": {note}" if note else ""))
    except Exception as exc:  # noqa: BLE001
        if ticket:
            svc.store.clear_ack(req.eventid, by)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if ticket:
        bg.add_task(_email_in_progress, svc, ticket, by, note)
    return {"ok": True, "result": result}


async def _email_in_progress(svc: Services, ticket: dict, by: str, note: str) -> None:
    mail, queued = formatter.email_in_progress(ticket, by, note), svc.mailer.blocked(ticket["id"])
    try:
        status, detail = ("failed", "chờ gửi sau thư trước của cùng sự cố") if queued \
            else await email_channel.send(*mail, svc.store.recipient_emails())
    except Exception as exc:  # noqa: BLE001
        status, detail = "failed", repr(exc)
    if status == "failed":
        svc.mailer.enqueue_alert(f"ack:{ticket['id']}", "in_progress", *mail, ticket["id"], error=None if queued else detail)
    log.info("event=%s ĐANG KHẮC PHỤC (%s) -> email: %s %s", ticket["event_id"], by, status, detail)


@app.post("/api/resolve")
async def resolve(req: ActionRequest, user: User, svc: Svc):
    """Kỹ thuật viên sửa xong, bấm "Đã khắc phục sự cố" -> đóng sự cố trong Zabbix.
    Email "ĐÃ KHẮC PHỤC" đi theo luồng RESOLVED bình thường (Zabbix gửi webhook)."""
    ticket = svc.store.get_ticket(req.eventid)
    if not ticket:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiếu của sự cố này. Nếu cần, đóng trực tiếp trong Zabbix.")
    _check_incident_owner(svc, ticket, user)
    if ticket["status"] != "OPEN":
        raise HTTPException(status_code=409, detail="Sự cố này đã đóng")
    if not ticket.get("ack_by"):
        raise HTTPException(status_code=409, detail="Hãy bấm \"Đang khắc phục sự cố\" trước")
    by, note = user["name"], one_line(req.message, 500)
    # Ghi trước khi đóng: webhook RESOLVED có thể tới ngay sau khi Zabbix đóng sự cố
    svc.store.set_resolved_by(req.eventid, by)
    # Sự cố cổng do nút demo tạo: "sửa" luôn (bật lại cổng), nếu không Zabbix mở lại sự cố ngay
    demo_link = None
    if svc.demo:
        try:
            demo_link = await svc.demo.restore_for_ticket(ticket)
        except DemoError as exc:
            log.warning("event=%s không bật lại được cổng demo: %s", req.eventid, exc)
    try:
        result = await svc.noc.close(req.eventid, f"Đã khắc phục – {by}" + (f": {note}" if note else ""))
    except Exception as exc:  # noqa: BLE001
        svc.store.set_resolved_by(req.eventid, None)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if demo_link:
        await svc.demo.after_resolve(demo_link)
    return {"ok": True, "result": result}


# ── Nút "Tạo sự cố demo" (xem demo.py) ──
class DemoRequest(BaseModel):
    link: str | None = None   # id tuyến trong lab/topology.json; trống/"random" = ngẫu nhiên


def _demo(svc: Services) -> Demo:
    if not (svc.demo and svc.demo.enabled):
        raise HTTPException(status_code=404, detail="Chưa bật chế độ demo (DEMO_TOKEN trong .env)")
    return svc.demo


@app.get("/api/demo")
def demo_info(svc: Svc):
    on = bool(svc.demo and svc.demo.enabled)
    return {"enabled": on, "links": Demo.links() if on else []}


@app.post("/api/demo/break")
async def demo_break(req: DemoRequest, _: Manager, svc: Svc):
    try:
        return {"ok": True, "link": await _demo(svc).break_link(req.link)}
    except DemoError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/demo/restore")
async def demo_restore(req: DemoRequest, _: Manager, svc: Svc):
    try:
        return {"ok": True, "restored": await _demo(svc).restore(req.link)}
    except DemoError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


class RecipientRequest(BaseModel):
    name: str
    email: str


@app.get("/api/recipients")
def list_recipients(_: Manager, svc: Svc):
    """Email nhận cảnh báo: cố định trong .env (SMTP_TO, chỉ xem) + thêm từ dashboard."""
    return {"fixed": settings.smtp_to, "users": svc.store.list_recipients()}


@app.post("/api/recipients")
def add_recipient(req: RecipientRequest, _: Manager, svc: Svc):
    name, addr = one_line(req.name, 80), req.email.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Nhập tên người nhận")
    if not valid_email(addr):
        raise HTTPException(status_code=422, detail="Email không hợp lệ")
    row = svc.store.add_recipient(name, addr)
    if row is None:
        raise HTTPException(status_code=409, detail="Email này đã có trong danh sách")
    return row


@app.delete("/api/recipients/{rid}")
def delete_recipient(rid: int, _: Manager, svc: Svc):
    if not svc.store.delete_recipient(rid):
        raise HTTPException(status_code=404, detail="Không tìm thấy người nhận")
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def noc_page():
    return (STATIC / "noc.html").read_text(encoding="utf-8")  # đọc mỗi lần: sửa giao diện chỉ cần F5


@app.get("/login", response_class=HTMLResponse)
def login_page():
    return (STATIC / "login.html").read_text(encoding="utf-8")


@app.get("/phieu", response_class=HTMLResponse)
def work_order_page():
    return (STATIC / "phieu.html").read_text(encoding="utf-8")


@app.get("/alerts", response_class=HTMLResponse)
def dashboard(svc: Svc):
    return views.alerts_page(svc.store)
