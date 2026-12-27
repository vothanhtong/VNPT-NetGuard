"""Bộ chạy kịch bản đặc tả hành vi (characterization) cho Alert Gateway.

Chạy gateway THẬT trong uvicorn (luồng nền), giả lập mọi hệ thống bên ngoài
(Telegram, SMS Gateway, SMTP, Zabbix API), bắn một chuỗi webhook như Zabbix
rồi in ra JSON đã chuẩn hoá: mọi tin đã gửi ra ngoài + mọi thứ API trả về.

Chỉ dựa vào giao diện công khai (HTTP + biến môi trường), không import hàm
nội bộ, nên chạy được trên cả code cũ lẫn code sau refactor:

    python tests/harness.py golden      # kịch bản đầy đủ
    python tests/harness.py race        # RESOLVED đến khi PROBLEM còn đang gửi
"""

import asyncio
import json
import os
import re
import smtplib
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP = tempfile.mkdtemp(prefix="ngw-")
os.environ.update({
    "DB_PATH": f"{TMP}/netguard.db",
    "ROUTING_FILE": str(ROOT / "routing.yaml"),
    "TOPOLOGY_FILE": str(ROOT.parent / "lab" / "topology.json"),
    "GATEWAY_TOKEN": "secret",
    "TELEGRAM_BOT_TOKEN": "123:abc",
    "TELEGRAM_CHAT_ID": "-100",
    "SMTP_HOST": "mail.test",
    "SMTP_PORT": "25",
    "SMS_MODE": "android",
    "SMS_GATEWAY_URL": "http://sms.test",
    "SMS_TO": "+84900000001",
    "SMS_ESCALATION_TO": "+84900000002",
    "ZBX_INTERNAL_URL": "http://zbx.test/api_jsonrpc.php",
})

OUTBOX: list[dict] = []           # mọi tin đã gửi ra ngoài, theo thứ tự
SLOW_TELEGRAM: set[str] = set()   # chuỗi đánh dấu -> Telegram phản hồi chậm 0.5s
FAIL_TELEGRAM: set[str] = set()   # chuỗi đánh dấu -> Telegram trả 400 (lỗi vĩnh viễn, không retry)
ZBX_CALLS: list[str] = []
# Sự cố Zabbix coi là đang mở (problem.get). None = mọi event đều đang mở.
ACTIVE_PROBLEMS: set[str] = set()
ZBX_STATE: dict = {"track_active": False}
ZBX_DOWN = threading.Event()                 # Zabbix API không phản hồi
_counter = {"tg": 0, "sms": 0}

# ---------------------------------------------------------------- Zabbix giả
TOPO = json.loads(Path(os.environ["TOPOLOGY_FILE"]).read_text(encoding="utf-8"))
HOSTS = [{"hostid": str(100 + i), "host": d["host"], "status": "0",
          "interfaces": [{"ip": d["ip"], "available": "1", "error": ""}]}
         for i, d in enumerate(TOPO["devices"]) if d["host"] != "asw-dl01"]  # 1 host "missing"


def _items() -> list[dict]:
    out, n = [], 0

    def add(hid, key, val, vt="3"):
        nonlocal n
        n += 1
        out.append({"itemid": str(n), "hostid": hid, "key_": key, "lastvalue": str(val),
                    "lastclock": "1700000000", "value_type": vt})

    for h in HOSTS:
        hid, name = h["hostid"], h["host"]
        down = name == "olt-vg01"
        add(hid, "icmpping", 0 if down else 1)
        add(hid, "icmppingsec", 0.0021, "0")
        add(hid, "icmppingloss", 100 if down else 0, "0")
        add(hid, "netguard.cpu.util", 12.5, "0")
        add(hid, "netguard.mem.util", 40, "0")
        add(hid, "netguard.sysdescr", f"Linux {name}", "1")
        for ln in TOPO["links"]:
            for side in ("a", "b"):
                if ln[side] == name:
                    ifn = ln[f"{side}_if"]
                    st = 2 if (name, ifn) == ("agg-nh01", "eth3") else 1
                    add(hid, f"netguard.if.status[{ifn}]", st)
                    add(hid, f"netguard.if.in[{ifn}]", 1000 * n)
                    add(hid, f"netguard.if.out[{ifn}]", 2000 * n)
    return out


ITEMS = _items()
TRIGGERS = [
    {"triggerid": "1", "description": "Thiết bị olt-vg01 mất kết nối (không phản hồi ICMP)", "priority": "5",
     "lastchange": "1700000100", "hosts": [{"host": "olt-vg01"}], "lastEvent": {"eventid": "9001", "acknowledged": "0"}},
    {"triggerid": "2", "description": "Interface eth3 trên agg-nh01 bị DOWN", "priority": "4",
     "lastchange": "1700000200", "hosts": [{"host": "agg-nh01"}], "lastEvent": {"eventid": "9002", "acknowledged": "1"}},
]


def _history(params: dict) -> list[dict]:
    rows = []
    for iid in params["itemids"]:
        for k in range(3):
            rows.append({"itemid": iid, "clock": str(1700000000 + 10 * k), "value": str(int(iid) * 10 + k)})
    return rows


def zabbix(req: dict):
    m, p = req["method"], req["params"]
    ZBX_CALLS.append(m)
    if m == "user.login":
        return "zbx-token"
    if m == "host.get":
        return [h for h in HOSTS if h["host"] in p["filter"]["host"]]
    if m == "item.get":
        return [i for i in ITEMS if i["hostid"] in p["hostids"]]
    if m == "trigger.get":
        return TRIGGERS
    if m == "history.get":
        return _history({"itemids": [i for i in p["itemids"]
                                     if next(x for x in ITEMS if x["itemid"] == i)["value_type"] == str(p["history"])]})
    if m == "event.acknowledge":
        return {"eventids": p["eventids"]}
    if m == "problem.get":
        ids = [str(e) for e in p["eventids"]]
        live = [e for e in ids if e in ACTIVE_PROBLEMS] if ZBX_STATE["track_active"] else ids
        return [{"eventid": e} for e in live]
    raise AssertionError(m)


# ---------------------------------------------------------------- HTTP giả
async def handler(req: httpx.Request) -> httpx.Response:
    host = req.url.host
    if host == "api.telegram.org":
        text = json.loads(req.content)["text"]
        if any(m in text for m in SLOW_TELEGRAM):
            await asyncio.sleep(0.5)
        if any(m in text for m in FAIL_TELEGRAM):
            OUTBOX.append({"ch": "telegram-FAILED", "text": text})
            return httpx.Response(400, text="Bad Request: chat not found")
        _counter["tg"] += 1
        OUTBOX.append({"ch": "telegram", "text": text})
        return httpx.Response(200, json={"ok": True, "result": {"message_id": _counter["tg"]}})
    if host == "sms.test":
        body = json.loads(req.content)
        _counter["sms"] += 1
        OUTBOX.append({"ch": "sms", "to": body["phoneNumbers"], "text": body["message"]})
        return httpx.Response(201, json={"id": f"sms-{_counter['sms']}"})
    if host == "zbx.test":
        if ZBX_DOWN.is_set():
            raise httpx.ConnectError("zabbix down")
        body = json.loads(req.content)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": zabbix(body)})
    raise AssertionError(f"unexpected outbound request {req.url}")


_RealAsyncClient = httpx.AsyncClient


class MockedAsyncClient(_RealAsyncClient):
    def __init__(self, *a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        super().__init__(*a, **kw)


httpx.AsyncClient = MockedAsyncClient  # gateway tạo client sau khi đã bị thay


class FakeSMTP:
    def __init__(self, host, port, **kw):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, **kw):
        pass

    def login(self, u, p):
        pass

    def send_message(self, msg):
        OUTBOX.append({"ch": "email", "to": msg["To"], "subject": msg["Subject"], "body": msg.get_content()})


smtplib.SMTP = FakeSMTP
smtplib.SMTP_SSL = FakeSMTP


# ---------------------------------------------------------------- server thật
_SERVER: dict = {}


def start_server() -> str:
    import uvicorn

    from app.main import app

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _SERVER.update(server=server, thread=thread)
    base = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            if httpx.get(base + "/health").status_code == 200:
                return base
        except httpx.HTTPError:
            time.sleep(0.02)
    raise RuntimeError("server không khởi động")


def alert(event_id, status="PROBLEM", severity=5, host="olt-vg01", trigger="", interface="{EVENT.TAGS.interface}",
          subject=None, **kw):
    sev_name = {5: "Disaster", 4: "High", 3: "Average", 2: "Warning", 1: "Information", 0: "Not classified"}[severity]
    return {
        "event_id": str(event_id), "status": status, "severity": str(severity), "severity_name": sev_name,
        "host": host, "host_ip": "172.30.0.99", "trigger": trigger, "opdata": kw.get("opdata", ""),
        "event_time": "2026.12.10 10:00:00", "recovery_time": "2026.12.10 10:05:00" if status != "PROBLEM" else "",
        "duration": "5m", "subject": subject or f"Problem: {trigger}", "message": f"Sự cố {trigger}",
        "interface": interface,
    }


def manager_cookies(base: str) -> dict:
    """Đăng nhập bằng một tài khoản quản lý tạo sẵn trong DB tạm (thao tác và `detail` cần quyền quản lý)."""
    from app.main import app
    app.state.svc.accounts.create("ql@lab.local", "Trực ca NOC", "manager", "mat-khau-thu")
    r = httpx.post(base + "/api/login", json={"email": "ql@lab.local", "password": "mat-khau-thu"})
    return dict(r.cookies)


class Client:
    def __init__(self, base: str):
        self.base = base
        self.h = {"X-NetGuard-Token": "secret"}

    def n_deliveries(self) -> tuple[int, int]:
        ev = httpx.get(self.base + "/api/events", params={"limit": 1000}).json()
        return len(ev), sum(len(e["deliveries"]) for e in ev)

    def send(self, payload: dict, wait: bool = True) -> int:
        before = self.n_deliveries()[0]
        r = httpx.post(self.base + "/webhook/zabbix", json=payload, headers=self.h)
        if wait:
            self.settle(before + 1)
        return r.status_code

    def settle(self, n_events: int) -> None:
        """Chờ xử lý nền xong: đủ số event và số delivery ngừng thay đổi."""
        last, stable = None, 0
        deadline = time.time() + 10
        while time.time() < deadline:
            cur = self.n_deliveries()
            if cur[0] >= n_events and cur == last:
                stable += 1
                if stable >= 3:
                    return
            else:
                stable = 0
            last = cur
            time.sleep(0.05)
        raise TimeoutError("gateway không xử lý xong")


# ---------------------------------------------------------------- chuẩn hoá
_VOLATILE = {"received_at", "sent_at", "latency_ms", "opened_at", "closed_at", "duration_s",
             "avg_ms", "max_ms", "mttr_s", "time"}


def scrub(x):
    if isinstance(x, dict):
        return {k: ("<t>" if k in _VOLATILE and x[k] is not None else scrub(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [scrub(v) for v in x]
    return x


def scrub_html(s: str) -> str:
    s = re.sub(r"\d\d/\d\d \d\d:\d\d:\d\d", "<t>", s)
    s = re.sub(r"\(\d+ms\)", "(<ms>)", s)
    s = re.sub(r"TB [\d.]+ms", "TB <ms>", s)
    s = re.sub(r"<td>-?\d+s</td>", "<td><s></td>", s)
    s = re.sub(r"MTTR: <b>[^<]*</b>", "MTTR: <b><t></b>", s)
    return s


def snapshot_api(base: str, ck: dict) -> dict:
    g = lambda p, **q: httpx.get(base + p, params=q, cookies=ck).json()  # noqa: E731
    return {
        "events": scrub(g("/api/events", limit=1000)),
        "events_filtered": scrub(g("/api/events", host="agg-nh01", status="resolved")),
        "tickets": scrub(g("/api/tickets", limit=1000)),
        "tickets_open": scrub(g("/api/tickets", status="open")),
        "stats": scrub(g("/api/stats")),
        "alerts_html": scrub_html(httpx.get(base + "/alerts").text),
    }


# ---------------------------------------------------------------- kịch bản
def golden() -> dict:
    base = start_server()
    c = Client(base)
    out: dict = {}

    out["health"] = httpx.get(base + "/health").json()
    out["bad_token"] = httpx.post(base + "/webhook/zabbix", json=alert(1, trigger="x"),
                                  headers={"X-NetGuard-Token": "wrong"}).status_code
    out["accepted"] = httpx.post(base + "/webhook/zabbix", json=alert(0, severity=1, trigger="Thông tin"),
                                 headers=c.h).json()
    c.settle(1)

    down = "Thiết bị olt-vg01 mất kết nối (không phản hồi ICMP)"
    ifdown = "Interface eth3 trên agg-nh01 bị DOWN"
    c.send(alert(101, trigger=down))                                   # CRITICAL: sms+telegram+email, có impact
    c.send(alert(101, trigger=down))                                   # Zabbix gửi lại -> retry
    c.send(alert(102, severity=4, host="agg-nh01", trigger=ifdown, interface="eth3"))  # + link_down_extra sms
    c.send(alert(103, severity=4, host="agg-nh01", trigger=ifdown, interface="eth3"))  # duplicate
    c.send(alert(102, status="RESOLVED", severity=4, host="agg-nh01", trigger=ifdown, interface="eth3"))
    c.send(alert(101, severity=5, trigger=down, subject=f"[ESCALATION] {down}"))       # leo thang
    c.send(alert(101, status="RESOLVED", trigger=down))
    c.send(alert(104, severity=2, host="agg-nt01",                                     # WARNING: chỉ email
                 trigger="Băng thông interface eth2 trên agg-nt01 vượt ngưỡng", opdata="In: 90 Mbps"))
    c.send(alert(105, severity=4, host="agg-nh01", trigger="Interface eth1 trên agg-nh01 bị DOWN",
                 interface="eth1"))                                                    # uplink down
    c.send(alert(106, severity=3, host="core-nt01", trigger="RAM core-nt01 vượt ngưỡng 85%"))
    FAIL_TELEGRAM.add("CPU core-nt01")
    c.send(alert(107, severity=4, host="core-nt01", trigger="CPU core-nt01 vượt ngưỡng 80%"))  # telegram lỗi
    c.send(alert(999, status="RESOLVED", host="x", trigger="không có phiếu"))         # chưa từng báo
    c.send(alert(108, severity=1, host="core-nt01", trigger="Thông tin"))              # INFO: không kênh

    flap = "Mất gói ICMP cao trên asw-nd01"
    for i in range(4):                                                                 # flapping lần 4
        c.send(alert(200 + i, severity=2, host="asw-nd01", trigger=flap))
        c.send(alert(200 + i, status="RESOLVED", severity=2, host="asw-nd01", trigger=flap))

    for i in range(6):                                                                 # alarm storm
        c.send(alert(300 + i, severity=3, host="olt-nt01", trigger=f"Sự cố storm {i}"))

    out["outbox"] = OUTBOX
    ck = manager_cookies(base)
    out["api"] = snapshot_api(base, ck)

    noc = httpx.get(base + "/api/noc", cookies=ck).json()
    out["noc"] = scrub(noc)
    out["ack"] = httpx.post(base + "/api/ack", json={"eventid": "9001"}, cookies=ck).json()
    out["ack_custom"] = httpx.post(base + "/api/ack", json={"eventid": "9002", "message": "ok"}, cookies=ck).json()
    return out


def race() -> dict:
    """PROBLEM đang gửi Telegram (chậm 0.5s) thì RESOLVED tới."""
    base = start_server()
    c = Client(base)
    trig = "Thiết bị olt-nt01 mất kết nối (không phản hồi ICMP)"
    SLOW_TELEGRAM.add("olt-nt01")
    c.send(alert(1, host="olt-nt01", trigger=trig), wait=False)
    time.sleep(0.15)
    c.send(alert(1, status="RESOLVED", host="olt-nt01", trigger=trig), wait=False)
    time.sleep(1.5)
    c.settle(2)
    return {"outbox": [o["ch"] + ":" + (o.get("text") or o["subject"]).splitlines()[0] for o in OUTBOX],
            "events": [(e["status"], e["suppressed"], len(e["deliveries"]))
                       for e in httpx.get(base + "/api/events").json()]}


def noc_burst() -> dict:
    """10 màn hình NOC cùng poll /api/noc: đếm số lời gọi Zabbix API."""
    base = start_server()

    async def burst():
        async with _RealAsyncClient(base_url=base) as cl:
            await asyncio.gather(*(cl.get("/api/noc") for _ in range(10)))

    asyncio.run(burst())
    return {"zabbix_calls": len(ZBX_CALLS)}


DOWN_VG = "Thiết bị olt-vg01 mất kết nối (không phản hồi ICMP)"


def _summary(base: str) -> dict:
    return {"outbox": [o["ch"] + ":" + (o.get("text") or o["subject"]).splitlines()[0] for o in OUTBOX],
            "events": [[e["event_id"], e["status"], e["suppressed"], sorted(d["channel"] for d in e["deliveries"])]
                       for e in reversed(httpx.get(base + "/api/events").json())],
            "tickets": [[t["event_id"], t["status"]] for t in reversed(httpx.get(base + "/api/tickets").json())]}


def lost_recovery() -> dict:
    """olt-vg01 down (ev 500), tin RESOLVED của ev 500 KHÔNG BAO GIỜ tới gateway
    (gateway khởi động lại lâu hơn số lần thử lại của Zabbix, hoặc `make reset` xoá host).
    Sau đó thiết bị down lại: Zabbix sinh event MỚI 501, rồi 502."""
    base = start_server()
    c = Client(base)
    ZBX_STATE["track_active"] = True
    c.send(alert(500, trigger=DOWN_VG))
    OUTBOX.append({"ch": "---", "text": "(mất tin RESOLVED của 500; thiết bị down lại)"})
    ACTIVE_PROBLEMS.add("501")                      # Zabbix: chỉ 501 đang là sự cố
    c.send(alert(501, trigger=DOWN_VG))
    c.send(alert(501, status="RESOLVED", trigger=DOWN_VG))
    ACTIVE_PROBLEMS.discard("501")
    ACTIVE_PROBLEMS.add("502")
    c.send(alert(502, trigger=DOWN_VG))
    return _summary(base)


def true_duplicate() -> dict:
    """Hai sự cố cùng host+trigger mà CẢ HAI đều đang mở trong Zabbix
    (trigger ở chế độ 'multiple problem events'): vẫn phải chặn bản thứ hai."""
    base = start_server()
    c = Client(base)
    ZBX_STATE["track_active"] = True
    ACTIVE_PROBLEMS.update({"600", "601"})
    c.send(alert(600, trigger=DOWN_VG))
    c.send(alert(601, trigger=DOWN_VG))
    return _summary(base)


def zabbix_unreachable() -> dict:
    """Như lost_recovery nhưng Zabbix API không trả lời khi gateway cần hỏi."""
    base = start_server()
    c = Client(base)
    ZBX_STATE["track_active"] = True
    c.send(alert(700, trigger=DOWN_VG))
    ZBX_DOWN.set()
    c.send(alert(701, trigger=DOWN_VG))
    return _summary(base)


def auth() -> dict:
    """Gateway bật NOC_PASSWORD: dashboard/API cần đăng nhập, webhook Zabbix vẫn chạy bằng token."""
    os.environ["NOC_PASSWORD"] = "pa:ss-w0rd"           # có dấu ':' để thử tách user:pass
    base = start_server()
    ok = ("noc", "pa:ss-w0rd")
    st = lambda r: r.status_code  # noqa: E731
    out = {
        "page_no_auth": st(httpx.get(base + "/")),
        "page_www_auth": httpx.get(base + "/").headers.get("www-authenticate"),
        "page_wrong": st(httpx.get(base + "/", auth=("noc", "sai"))),
        "page_ok": st(httpx.get(base + "/", auth=ok)),
        "api_no_auth": st(httpx.get(base + "/api/events")),
        "docs_no_auth": st(httpx.get(base + "/docs")),
        "ack_no_auth": st(httpx.post(base + "/api/ack", json={"eventid": "9001"})),
        "health_no_auth": st(httpx.get(base + "/health")),
        "evil_host": st(httpx.get(base + "/health", headers={"Host": "attacker.example"})),
        "evil_host_with_auth": st(httpx.get(base + "/", auth=ok, headers={"Host": "attacker.example:8000"})),
        "zabbix_host": st(httpx.get(base + "/health", headers={"Host": "alert-gateway:8000"})),
    }
    r = httpx.post(base + "/webhook/zabbix", json=alert(1, trigger=DOWN_VG), headers={"X-NetGuard-Token": "secret"})
    out["webhook_token_only"] = r.status_code
    deadline = time.time() + 5
    while time.time() < deadline and len(OUTBOX) < 3:
        time.sleep(0.05)
    out["alerts_sent"] = sorted(o["ch"] for o in OUTBOX)
    return out


if __name__ == "__main__":
    result = {"golden": golden, "race": race, "noc_burst": noc_burst, "lost_recovery": lost_recovery,
              "true_duplicate": true_duplicate, "zabbix_unreachable": zabbix_unreachable,
              "auth": auth}[sys.argv[1]]()
    print(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True), flush=True)
    # Dừng server đàng hoàng: thoát process khi luồng daemon còn chạy trong mã C
    # (sqlite/ssl) có thể gây segfault lúc CPython dọn dẹp.
    if _SERVER:
        _SERVER["server"].should_exit = True
        _SERVER["thread"].join(timeout=15)
