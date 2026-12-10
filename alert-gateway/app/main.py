"""NetGuard Alert Gateway – nhận webhook từ Zabbix, phân kênh theo mức độ,
chống nhiễu, tạo phiếu sự cố và gửi Telegram / Email / SMS.

File này chỉ nối các thành phần và khai báo HTTP route:
    pipeline.py  xử lý cảnh báo      store.py   SQLite
    noc.py       dữ liệu dashboard   views.py   trang /alerts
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

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import channels, views
from .config import routing, settings
from .models import ZabbixAlert
from .noc import NocService, ZabbixClient
from .pipeline import Pipeline
from .security import Guard, setup_logging
from .store import Store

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
            a = ZabbixAlert.model_validate(row["payload"])
            task = asyncio.create_task(self.handle(row["id"], a, row["received_at"]))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        return len(pending)


@asynccontextmanager
async def lifespan(app: FastAPI):
    http = httpx.AsyncClient(timeout=15)
    store = Store(settings.db_path)
    zbx = ZabbixClient(http, settings.zbx_url, settings.zbx_user, settings.zbx_password)
    pipeline = Pipeline(store, routing, http, active_problems=zbx.active_problems)
    svc = app.state.svc = Services(store, pipeline,
                                   NocService(zbx, settings.noc_cache_seconds), set())
    store.inbox_prune(time.time() - INBOX_RETENTION_S)
    if n := svc.replay_inbox():
        log.warning("phát lại %d cảnh báo chưa xử lý xong từ lần chạy trước", n)
    if not settings.gateway_token:
        log.warning("GATEWAY_TOKEN trống: /webhook/zabbix nhận yêu cầu không xác thực")
    elif settings.gateway_token == EXAMPLE_TOKEN:
        log.warning("GATEWAY_TOKEN đang là giá trị mẫu công khai trong .env.example: hãy đổi")
    if not settings.noc_password:
        log.warning("NOC_PASSWORD trống: dashboard và /api/* (kể cả ACK) không yêu cầu đăng nhập. "
                    "Chỉ an toàn khi cổng 8000 chỉ mở cho 127.0.0.1 (BIND_ADDR mặc định)")
    yield
    if svc.tasks:
        await asyncio.wait(svc.tasks, timeout=10)
    await http.aclose()


app = FastAPI(title="VNPT-NetGuard Alert Gateway", lifespan=lifespan)
app.add_middleware(Guard, allowed_hosts=settings.allowed_hosts,
                   user=settings.noc_user, password=settings.noc_password)


def _services(request: Request) -> Services:
    return request.app.state.svc


Svc = Annotated[Services, Depends(_services)]


def _token_ok(given: str | None) -> bool:
    if not settings.gateway_token:
        return True
    return hmac.compare_digest((given or "").encode(), settings.gateway_token.encode())


@app.post("/webhook/zabbix")
async def webhook(a: ZabbixAlert, bg: BackgroundTasks, svc: Svc,
                  x_netguard_token: str | None = Header(default=None)):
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


@app.get("/api/events")
def events(svc: Svc, since: float = 0, host: str | None = None, status: str | None = None,
           limit: int = Query(100, ge=1, le=MAX_LIMIT)):
    return svc.store.list_events(since, host, status, limit)


@app.get("/api/tickets")
def tickets(svc: Svc, status: str | None = None, limit: int = Query(100, ge=1, le=MAX_LIMIT)):
    return svc.store.list_tickets(status, limit)


@app.get("/api/stats")
def stats(svc: Svc):
    return svc.store.stats()


@app.get("/api/noc")
async def noc_data(svc: Svc):
    """Dữ liệu cho NOC Dashboard: trạng thái Zabbix + nhật ký cảnh báo đã gửi."""
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    data: dict = {"zabbix_error": None}
    try:
        data.update(await svc.noc.snapshot())
    except Exception as exc:  # noqa: BLE001
        data["zabbix_error"] = str(exc)
    data["alerts"] = svc.store.list_events(limit=25)
    data["channels_today"] = svc.store.channel_counts(midnight)
    data["channels_config"] = channels.status()
    data["stats"] = svc.store.stats()
    return data


class AckRequest(BaseModel):
    eventid: str
    message: str = "Đã tiếp nhận, đang xử lý (xác nhận từ NOC Dashboard)"


@app.post("/api/ack")
async def ack(req: AckRequest, svc: Svc):
    """Trực ca bấm "Xác nhận xử lý" -> ACK trong Zabbix -> dừng leo thang SMS trưởng ca."""
    try:
        return {"ok": True, "result": await svc.noc.acknowledge(req.eventid, req.message)}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/", response_class=HTMLResponse)
def noc_page():
    return (STATIC / "noc.html").read_text(encoding="utf-8")  # đọc mỗi lần: sửa giao diện chỉ cần F5


@app.get("/alerts", response_class=HTMLResponse)
def dashboard(svc: Svc):
    return views.alerts_page(svc.store)
