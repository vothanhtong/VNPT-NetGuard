"""NetGuard Alert Gateway – nhận webhook từ Zabbix, phân kênh theo mức độ,
chống nhiễu, tạo phiếu sự cố và gửi Telegram / Email / SMS."""
import asyncio
import html
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from pathlib import Path

from . import formatter, noc, ports
from .channels import email, sms, telegram
from .config import routing, settings
from .correlator import Correlator
from .store import Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("netguard")

STATIC = Path(__file__).parent / "static"
store = Store(settings.db_path)
correlator = Correlator(store, routing.get("correlation", {}))
http: httpx.AsyncClient


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global http
    http = httpx.AsyncClient(timeout=15)
    yield
    await http.aclose()


app = FastAPI(title="VNPT-NetGuard Alert Gateway", lifespan=lifespan)


class ZabbixAlert(BaseModel):
    """Payload do media type webhook "NetGuard Gateway" trong Zabbix gửi sang."""
    event_id: str
    status: str                     # {EVENT.STATUS}: PROBLEM | RESOLVED
    severity: int = 0               # {EVENT.NSEVERITY}
    severity_name: str = ""         # {EVENT.SEVERITY}
    host: str
    host_ip: str = ""
    trigger: str
    opdata: str = ""
    event_time: str = ""
    recovery_time: str = ""
    duration: str = ""
    subject: str = ""
    message: str = ""
    interface: str = ""             # {EVENT.TAGS.interface}: cổng bị sự cố (nếu có)

    def model_post_init(self, _ctx) -> None:
        for k, v in self.__dict__.items():
            if isinstance(v, str):
                object.__setattr__(self, k, v.strip())

    @property
    def state(self) -> str:
        return "RESOLVED" if self.status.upper() in ("RESOLVED", "OK") else "PROBLEM"

    @property
    def is_escalation(self) -> bool:
        return self.subject.startswith("[ESCALATION]")

    @property
    def port(self) -> dict:
        """Cổng nối tới thiết bị nào, ảnh hưởng tới đâu (tra lab/topology.json)."""
        return ports.describe(self.host, self.trigger, self.interface)


def level_of(severity: int) -> str:
    return routing["levels"].get(severity, "INFO")


def channels_for(a: ZabbixAlert, level: str) -> list[str]:
    """Kênh theo mức độ; đứt cổng nối tới trạm khác thì thêm các kênh trong link_down_extra.
    Dùng chung cho cả SỰ CỐ và ĐÃ KHẮC PHỤC để người nhận tin sự cố cũng nhận tin khắc phục."""
    chs = list(routing["channels"].get(level, []))
    if a.port.get("impact") and a.port.get("port"):
        chs += [c for c in routing.get("link_down_extra", []) if c not in chs]
    return chs


async def deliver(event_row: int, a: ZabbixAlert, level: str, ticket_id: int | None,
                  channels: list[str], escalation: bool = False) -> bool:
    async def one(ch: str) -> tuple[str, str]:
        try:
            if ch == "telegram":
                return await telegram.send(http, formatter.telegram(a, level, ticket_id, escalation))
            if ch == "email":
                return await email.send(*formatter.email(a, level, ticket_id, escalation))
            if ch == "sms":
                numbers = (settings.sms_escalation_to or settings.sms_to) if escalation else settings.sms_to
                return await sms.send(http, formatter.sms(a, level, ticket_id, escalation), numbers)
            return "skipped", f"kênh không hỗ trợ: {ch}"
        except Exception as exc:  # noqa: BLE001 – ghi nhận lỗi kênh, không làm hỏng kênh khác
            return "failed", repr(exc)

    async def run(ch: str) -> bool:
        status, detail = await one(ch)
        store.add_delivery(event_row, ch, status, detail)
        log.info("event=%s %s -> %s: %s %s", a.event_id, a.state, ch, status, detail)
        return status == "ok"

    results = await asyncio.gather(*(run(ch) for ch in channels))
    return any(results)


async def process(a: ZabbixAlert, received_at: float) -> None:
    level = level_of(a.severity)

    # 1) Sự cố đã khắc phục -> đóng phiếu, báo qua đúng các kênh đã báo sự cố
    if a.state == "RESOLVED":
        ticket = store.get_ticket(a.event_id)
        store.close_ticket(a.event_id)
        notified = bool(ticket and ticket["notified"])
        row = store.add_event(a, level, received_at, False, None if notified else "not-notified",
                              ticket["id"] if ticket else None)
        if notified:
            await deliver(row, a, level, ticket["id"], channels_for(a, level))
        return

    # 2) Leo thang: luôn gửi, không qua bộ lọc trùng
    if a.is_escalation:
        ticket = store.get_ticket(a.event_id)
        row = store.add_event(a, level, received_at, True, None, ticket["id"] if ticket else None)
        await deliver(row, a, level, ticket["id"] if ticket else None, routing["escalation"], escalation=True)
        return

    # 3) Sự cố mới -> lọc nhiễu, mở phiếu, phân kênh theo mức độ
    suppressed, storm_summary = correlator.check_problem(a)
    ticket_id = None if suppressed in ("retry", "duplicate") else store.open_ticket(a, level)
    row = store.add_event(a, level, received_at, False, suppressed, ticket_id)

    if suppressed is None:
        if await deliver(row, a, level, ticket_id, channels_for(a, level)):
            store.mark_notified(ticket_id)
    elif storm_summary:
        window = routing.get("correlation", {}).get("storm_window_seconds", 60)
        status, detail = await telegram.send(http, formatter.storm_summary(correlator.storm_size(), window))
        store.add_delivery(row, "telegram-storm", status, detail)
    else:
        log.info("event=%s bị chặn (%s)", a.event_id, suppressed)


@app.post("/webhook/zabbix")
async def webhook(a: ZabbixAlert, bg: BackgroundTasks, x_netguard_token: str | None = Header(default=None)):
    if settings.gateway_token and x_netguard_token != settings.gateway_token:
        raise HTTPException(status_code=401, detail="invalid token")
    bg.add_task(process, a, time.time())
    return {"accepted": True, "event_id": a.event_id}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/events")
def events(since: float = 0, host: str | None = None, status: str | None = None, limit: int = 100):
    return store.list_events(since, host, status, limit)


@app.get("/api/tickets")
def tickets(status: str | None = None, limit: int = 100):
    return store.list_tickets(status, limit)


@app.get("/api/stats")
def stats():
    return store.stats()


@app.get("/api/noc")
async def noc_data():
    """Dữ liệu cho NOC Dashboard: trạng thái Zabbix + nhật ký cảnh báo đã gửi."""
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    data = {"zabbix_error": None}
    try:
        data.update(await noc.snapshot(http))
    except Exception as exc:  # noqa: BLE001
        data["zabbix_error"] = str(exc)
    for h in data.get("hosts", []):        # cổng nào nối tới thiết bị nào
        for name, i in h.get("interfaces", {}).items():
            p = ports.peer(h["host"], name)
            i["peer"] = p["label"] if p else ""
    for pr in data.get("problems", []):    # cổng + phạm vi ảnh hưởng của sự cố
        pr["detail"] = ports.describe(pr["host"], pr["name"])
    data["alerts"] = store.list_events(limit=25)
    data["channels_today"] = store.channel_counts(midnight)
    data["channels_config"] = {
        "sms": settings.sms_mode if settings.sms_to else "off",
        "email": settings.smtp_host or "off",
        "telegram": "on" if settings.telegram_token and settings.telegram_chat_id else "off",
    }
    data["stats"] = store.stats()
    return data


class AckRequest(BaseModel):
    eventid: str
    message: str = "Đã tiếp nhận, đang xử lý (xác nhận từ NOC Dashboard)"


@app.post("/api/ack")
async def ack(req: AckRequest):
    """Trực ca bấm "Xác nhận xử lý" -> ACK trong Zabbix -> dừng leo thang SMS trưởng ca."""
    try:
        return {"ok": True, "result": await noc.acknowledge(http, req.eventid, req.message)}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/", response_class=HTMLResponse)
def noc_page():
    return (STATIC / "noc.html").read_text(encoding="utf-8")


def _t(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%d/%m %H:%M:%S") if ts else "-"


@app.get("/alerts", response_class=HTMLResponse)
def dashboard():
    e = html.escape
    ev_rows = "".join(
        f"<tr class='{x['status'].lower()}'><td>{_t(x['received_at'])}</td><td>{e(x['level'])}</td>"
        f"<td>{e(x['status'])}{' ⏫' if x['is_escalation'] else ''}</td><td>{e(x['host'])}</td>"
        f"<td>{e(x['trigger'])}</td><td>{e(x['suppressed'] or '')}</td><td>"
        + " ".join(f"{d['channel']}:{d['status']}({int(d['latency_ms'] or 0)}ms)" for d in x["deliveries"])
        + "</td></tr>"
        for x in store.list_events(limit=50))
    tk_rows = "".join(
        f"<tr><td>#{t['id']}</td><td>{e(t['status'])}</td><td>{e(t['level'])}</td><td>{e(t['host'])}</td>"
        f"<td>{e(t['trigger'])}</td><td>{_t(t['opened_at'])}</td><td>{_t(t['closed_at'])}</td>"
        f"<td>{int(t['duration_s'] or 0)}s</td></tr>"
        for t in store.list_tickets(limit=30))
    s = store.stats()
    lat = " · ".join(f"{c['channel']}: TB {c['avg_ms']}ms" for c in s["channel_latency_ms"]) or "-"
    return f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="10"><title>NetGuard Alert Gateway</title>
<style>body{{font:14px system-ui;margin:24px;color:#222}}table{{border-collapse:collapse;width:100%;margin-bottom:28px}}
td,th{{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left}}th{{background:#f4f4f4}}
tr.problem td:nth-child(3){{color:#c0392b;font-weight:600}}tr.resolved td:nth-child(3){{color:#27ae60;font-weight:600}}</style></head>
<body><h2>VNPT-NetGuard · Alert Gateway</h2>
<p>Phiếu đang mở: <b>{s['open_tickets']}</b> · MTTR: <b>{s['mttr_s'] or '-'}s</b> · Độ trễ gửi: {lat}</p>
<h3>Phiếu sự cố</h3><table><tr><th>Ticket</th><th>Trạng thái</th><th>Mức</th><th>Thiết bị</th><th>Sự cố</th>
<th>Mở</th><th>Đóng</th><th>Thời gian</th></tr>{tk_rows}</table>
<h3>Sự kiện cảnh báo</h3><table><tr><th>Nhận lúc</th><th>Mức</th><th>Trạng thái</th><th>Thiết bị</th><th>Sự cố</th>
<th>Lọc</th><th>Kênh gửi</th></tr>{ev_rows}</table></body></html>"""
