"""Lấy dữ liệu realtime từ Zabbix API cho trang NOC Dashboard.

Mỗi màn hình NOC poll /api/noc 5 giây/lần, mỗi lần cần 5 lời gọi Zabbix (có
history.get tới 20.000 điểm). Trước đây N màn hình = N lần tải đó. Giờ:
- NocService giữ một bản chụp dùng chung trong NOC_CACHE_SECONDS và chỉ để MỘT
  request đi lấy khi hết hạn (single-flight), các request khác chờ dùng chung kết quả.
- Các lời gọi độc lập (item.get / trigger.get, history theo 2 kiểu giá trị) chạy song song.
- ACK xong thì xoá cache để dashboard thấy ngay trạng thái "đã xác nhận".
"""
import asyncio
import time
from collections import defaultdict

import httpx

from . import ports
from .topology import DEVICES, LINKS, REGION

HISTORY_SECONDS = 15 * 60
BW_THRESHOLD = 50_000_000   # khớp macro {$IF.BW.MAX} trong Zabbix
_CHART_KEYS = ("netguard.cpu.util", "netguard.mem.util")
_TRAFFIC_PREFIX = ("netguard.if.in[", "netguard.if.out[")
_IF_STATUS = "netguard.if.status["


class ZabbixClient:
    """JSON-RPC client: đăng nhập lười, tự đăng nhập lại khi phiên hết hạn.
    Khoá đăng nhập để nhiều request đồng thời không cùng gọi user.login."""

    def __init__(self, http: httpx.AsyncClient, url: str, user: str, password: str):
        self.http, self.url, self.user, self.password = http, url, user, password
        self.token: str | None = None
        self._n = 0
        self._login_lock = asyncio.Lock()

    async def _rpc(self, method: str, params, token: str | None):
        self._n += 1
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        r = await self.http.post(self.url, json={"jsonrpc": "2.0", "method": method, "params": params, "id": self._n},
                                 headers=headers, timeout=10)
        return r.json()

    async def _ensure_token(self) -> str:
        async with self._login_lock:
            if not self.token:
                res = await self._rpc("user.login", {"username": self.user, "password": self.password}, None)
                if "error" in res:
                    raise RuntimeError(f"user.login: {res['error']}")
                self.token = res["result"]
            return self.token

    async def call(self, method: str, params):
        token = self.token or await self._ensure_token()
        res = await self._rpc(method, params, token)
        if "error" in res:
            err = str(res["error"]).lower()
            if "re-login" in err or "not authorized" in err:
                if self.token == token:      # chỉ request đầu tiên xoá token hỏng
                    self.token = None
                res = await self._rpc(method, params, await self._ensure_token())
            if "error" in res:
                raise RuntimeError(f"{method}: {res['error']}")
        return res["result"]

    async def active_problems(self, event_ids: list[str]) -> set[str]:
        """Trong event_ids, những event Zabbix còn coi là sự cố chưa khắc phục.
        problem.get mặc định (recent=false) chỉ trả sự cố chưa OK; host/trigger đã
        bị xoá thì sự cố cũng không còn."""
        res = await self.call("problem.get", {"eventids": event_ids, "output": ["eventid"]})
        return {str(r["eventid"]) for r in res}


def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


async def _history(zbx: ZabbixClient, items: list[dict], host_of: dict[str, str], now: int) -> dict[str, dict[str, list]]:
    """Lịch sử 15 phút cho biểu đồ (CPU/RAM = float, traffic = unsigned): host -> key -> [[clock, value]]."""
    want = {it["itemid"]: it for it in items
            if it["key_"] in _CHART_KEYS or it["key_"].startswith(_TRAFFIC_PREFIX)}
    by_type = {vt: [i for i, it in want.items() if it["value_type"] == vt] for vt in ("0", "3")}
    queries = [(vt, ids) for vt, ids in by_type.items() if ids]
    results = await asyncio.gather(*(zbx.call("history.get", {
        "history": int(vt), "itemids": ids, "time_from": now - HISTORY_SECONDS,
        "output": ["itemid", "clock", "value"], "sortfield": "clock", "sortorder": "ASC", "limit": 20000})
        for vt, ids in queries))
    series: dict[str, dict[str, list]] = {}
    for hist in results:
        for h in hist:
            it = want[h["itemid"]]
            series.setdefault(host_of[it["hostid"]], {}).setdefault(it["key_"], []).append([int(h["clock"]), float(h["value"])])
    return series


def _host_row(d: dict, h: dict | None, vals: dict[str, dict], probs: list[dict], series: dict) -> dict:
    if not h:
        return {**d, "status": "missing"}

    def last(k):
        return _num(vals.get(k, {}).get("lastvalue"))

    ifaces = {}
    for k in vals:
        if k.startswith(_IF_STATUS):
            name = k[len(_IF_STATUS):-1]
            ifaces[name] = {"status": int(last(k) or 0),
                            "in": last(f"netguard.if.in[{name}]") or 0,
                            "out": last(f"netguard.if.out[{name}]") or 0}
    ping = last("icmpping")
    s = series.get(d["host"], {})
    return {
        **d, "ip": h["interfaces"][0]["ip"] if h["interfaces"] else "",
        "snmp": h["interfaces"][0]["available"] if h["interfaces"] else "0",
        "status": "down" if ping == 0 else ("up" if ping == 1 else "unknown"),
        "severity": max((int(t["priority"]) for t in probs), default=0),
        "cpu": last("netguard.cpu.util"), "mem": last("netguard.mem.util"),
        "rtt_ms": round((last("icmppingsec") or 0) * 1000, 2), "loss": last("icmppingloss"),
        "onu_total": last("netguard.onu.total"), "onu_online": last("netguard.onu.online"),
        "uptime": last("netguard.uptime"), "descr": vals.get("netguard.sysdescr", {}).get("lastvalue", ""),
        "interfaces": dict(sorted(ifaces.items())),
        "series": {"cpu": s.get("netguard.cpu.util", []), "mem": s.get("netguard.mem.util", [])},
    }


def _avg(v: list[float]) -> float:
    return sum(v) / len(v)


def _link_row(ln: dict, hmap: dict, series: dict) -> dict:
    a, b = hmap.get(ln["a"], {}), hmap.get(ln["b"], {})
    ia = a.get("interfaces", {}).get(ln["a_if"], {})
    ib = b.get("interfaces", {}).get(ln["b_if"], {})
    down = a.get("status") == "down" or b.get("status") == "down" or ia.get("status") == 2 or ib.get("status") == 2
    sa = series.get(ln["a"], {})
    s_ab = sa.get(f"netguard.if.out[{ln['a_if']}]", [])
    s_ba = sa.get(f"netguard.if.in[{ln['a_if']}]", [])

    def agg(pts, f):
        return f([v for _, v in pts]) if pts else 0

    return {**ln, "status": "down" if down else "up", "threshold": BW_THRESHOLD,
            "a_to_b": ia.get("out", 0), "b_to_a": ia.get("in", 0),
            "peak_a_to_b": agg(s_ab, max), "peak_b_to_a": agg(s_ba, max),
            "avg_a_to_b": agg(s_ab, _avg), "avg_b_to_a": agg(s_ba, _avg),
            "series": {"a_to_b": s_ab, "b_to_a": s_ba}}


async def snapshot(zbx: ZabbixClient) -> dict:
    names = [d["host"] for d in DEVICES]
    hosts = await zbx.call("host.get", {
        "output": ["hostid", "host", "status"], "filter": {"host": names},
        "selectInterfaces": ["ip", "available", "error"]})
    by_id = {h["hostid"]: h for h in hosts}
    hostids = list(by_id)

    if hostids:
        items, triggers = await asyncio.gather(
            zbx.call("item.get", {
                "hostids": hostids, "output": ["itemid", "hostid", "key_", "lastvalue", "lastclock", "value_type"]}),
            zbx.call("trigger.get", {
                "hostids": hostids, "output": ["triggerid", "description", "priority", "lastchange"],
                "filter": {"value": 1}, "monitored": True, "skipDependent": True,
                "expandDescription": True, "selectHosts": ["host"], "selectLastEvent": ["eventid", "acknowledged"],
                "sortfield": "priority", "sortorder": "DESC"}))
    else:
        # Zabbix hiểu hostids rỗng là "mọi host": không gọi để khỏi kéo cả hệ thống về
        items, triggers = [], []

    # Gom theo host MỘT lần (trước đây quét lại toàn bộ items/triggers cho từng thiết bị)
    items_by_host: dict[str, dict[str, dict]] = defaultdict(dict)
    for it in items:
        items_by_host[it["hostid"]][it["key_"]] = it
    triggers_by_host: dict[str, list[dict]] = defaultdict(list)
    for t in triggers:
        triggers_by_host[t["hosts"][0]["host"]].append(t)

    now = int(time.time())
    series = await _history(zbx, items, {hid: h["host"] for hid, h in by_id.items()}, now)

    host_by_name = {h["host"]: h for h in reversed(hosts)}   # giữ host đầu tiên nếu trùng tên
    out_hosts = []
    for d in DEVICES:
        h = host_by_name.get(d["host"])
        out_hosts.append(_host_row(d, h, items_by_host.get(h["hostid"], {}) if h else {},
                                   triggers_by_host.get(d["host"], []), series))

    hmap = {h["host"]: h for h in out_hosts}
    out_links = [_link_row(ln, hmap, series) for ln in LINKS]
    problems = [{"host": t["hosts"][0]["host"], "name": t["description"], "severity": int(t["priority"]),
                 "eventid": (t.get("lastEvent") or {}).get("eventid"),
                 "since": int(t["lastchange"]),
                 "acked": (t.get("lastEvent") or {}).get("acknowledged") == "1"} for t in triggers]
    return {"time": now, "region": REGION, "hosts": out_hosts, "links": out_links, "problems": problems}


def enrich(data: dict) -> dict:
    """Thêm thông tin đấu nối: cổng nối tới đâu, sự cố ảnh hưởng tới đâu."""
    for h in data.get("hosts", []):
        for name, i in h.get("interfaces", {}).items():
            p = ports.peer(h["host"], name)
            i["peer"] = p["label"] if p else ""
    for pr in data.get("problems", []):
        pr["detail"] = ports.describe(pr["host"], pr["name"])
    return data


class NocService:
    """Bản chụp Zabbix dùng chung cho mọi màn hình NOC (TTL + single-flight).
    Lỗi Zabbix cũng được nhớ trong TTL để khi Zabbix chết, N màn hình không
    xếp hàng chờ timeout N lần."""

    def __init__(self, zbx: ZabbixClient, ttl: float):
        self.zbx, self.ttl = zbx, ttl
        self._lock = asyncio.Lock()
        self._value: dict | None = None
        self._error: Exception | None = None
        self._at = float("-inf")

    def _fresh(self) -> bool:
        return time.monotonic() - self._at < self.ttl

    def _result(self) -> dict:
        if self._error is not None:
            raise self._error
        return self._value

    async def snapshot(self) -> dict:
        """Trả bản chụp (KHÔNG được sửa: dùng chung giữa các request)."""
        if self._fresh():
            return self._result()
        async with self._lock:
            if not self._fresh():
                try:
                    self._value, self._error = enrich(await snapshot(self.zbx)), None
                except Exception as exc:  # noqa: BLE001 – báo lỗi cho dashboard, không làm sập API
                    self._value, self._error = None, exc
                self._at = time.monotonic()
            return self._result()

    def invalidate(self) -> None:
        self._at = float("-inf")

    async def acknowledge(self, eventid: str, message: str) -> dict:
        """Xác nhận sự cố trong Zabbix (dừng leo thang). action 6 = acknowledge + add message."""
        res = await self.zbx.call("event.acknowledge", {"eventids": [eventid], "action": 6, "message": message[:2048]})
        self.invalidate()
        return res

    async def check_now(self, pairs: list[tuple[str, str]]) -> int:
        """Yêu cầu Zabbix đọc NGAY các item (host, key) thay vì chờ chu kỳ poll ("Execute now",
        task type 6). Dùng cho nút demo: cắt cổng xong là trigger chạy trong vài giây."""
        hosts = await self.zbx.call("host.get", {"output": ["hostid", "host"],
                                                 "filter": {"host": sorted({h for h, _ in pairs})}})
        hid = {h["host"]: h["hostid"] for h in hosts}
        if not hid:     # hostids rỗng = "mọi host" với Zabbix
            return 0
        items = await self.zbx.call("item.get", {"output": ["itemid", "hostid", "key_"], "hostids": list(hid.values()),
                                                 "filter": {"key_": sorted({k for _, k in pairs})}})
        want = {(hid[h], k) for h, k in pairs if h in hid}
        ids = [i["itemid"] for i in items if (i["hostid"], i["key_"]) in want]
        if ids:
            await self.zbx.call("task.create", [{"type": 6, "request": {"itemid": i}} for i in ids])
        self.invalidate()
        return len(ids)

    async def close(self, eventid: str, message: str) -> dict:
        """Đóng sự cố bằng tay (action 1 = close + 4 = add message). Trigger phải bật
        "Allow manual close" (bootstrap.py đặt sẵn). Zabbix tạo sự kiện OK -> webhook RESOLVED
        -> gateway báo "đã khắc phục". Nếu lỗi thật vẫn còn, lần đánh giá trigger tiếp theo
        sẽ mở sự cố mới và cảnh báo lại."""
        res = await self.zbx.call("event.acknowledge", {"eventids": [eventid], "action": 5, "message": message[:2048]})
        self.invalidate()
        return res
