"""Lấy dữ liệu realtime từ Zabbix API cho trang NOC Dashboard."""
import json
import os
import time
from pathlib import Path

import httpx

ZBX_URL = os.environ.get("ZBX_INTERNAL_URL", "http://zabbix-web:8080/api_jsonrpc.php")
ZBX_USER = os.environ.get("ZBX_USER", "Admin")
ZBX_PASSWORD = os.environ.get("ZBX_PASSWORD", "zabbix")

# Sơ đồ đấu nối + vị trí địa lý: đọc từ lab/topology.json (khớp docker-compose.yml)
_TOPO_PATH = Path(os.environ.get("TOPOLOGY_FILE", Path(__file__).resolve().parents[2] / "lab" / "topology.json"))
TOPOLOGY = json.loads(_TOPO_PATH.read_text(encoding="utf-8"))
DEVICES = TOPOLOGY["devices"]
LINKS = TOPOLOGY["links"]
HISTORY_SECONDS = 15 * 60
BW_THRESHOLD = 50_000_000   # khớp macro {$IF.BW.MAX} trong Zabbix


class Zabbix:
    def __init__(self):
        self.token: str | None = None
        self.n = 0

    async def call(self, client: httpx.AsyncClient, method: str, params, _retry: bool = True):
        if not self.token and method != "user.login":
            self.token = await self.call(client, "user.login", {"username": ZBX_USER, "password": ZBX_PASSWORD})
        self.n += 1
        headers = {"Authorization": f"Bearer {self.token}"} if self.token and method != "user.login" else {}
        r = await client.post(ZBX_URL, json={"jsonrpc": "2.0", "method": method, "params": params, "id": self.n},
                              headers=headers, timeout=10)
        res = r.json()
        if "error" in res:
            err = str(res["error"]).lower()
            if _retry and ("re-login" in err or "not authorized" in err):
                self.token = None
                return await self.call(client, method, params, _retry=False)
            raise RuntimeError(f"{method}: {res['error']}")
        return res["result"]


zbx = Zabbix()


def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


async def snapshot(client: httpx.AsyncClient) -> dict:
    names = [d["host"] for d in DEVICES]
    hosts = await zbx.call(client, "host.get", {
        "output": ["hostid", "host", "status"], "filter": {"host": names},
        "selectInterfaces": ["ip", "available", "error"]})
    by_id = {h["hostid"]: h for h in hosts}
    hostids = list(by_id)

    items = await zbx.call(client, "item.get", {
        "hostids": hostids, "output": ["itemid", "hostid", "key_", "lastvalue", "lastclock", "value_type"]})
    triggers = await zbx.call(client, "trigger.get", {
        "hostids": hostids, "output": ["triggerid", "description", "priority", "lastchange"],
        "filter": {"value": 1}, "monitored": True, "skipDependent": True,
        "expandDescription": True, "selectHosts": ["host"], "selectLastEvent": ["eventid", "acknowledged"],
        "sortfield": "priority", "sortorder": "DESC"})

    # Lịch sử 15 phút cho biểu đồ (CPU/RAM = float, traffic = unsigned)
    now = int(time.time())
    want = {}
    for it in items:
        k = it["key_"]
        if k in ("netguard.cpu.util", "netguard.mem.util") or k.startswith(("netguard.if.in[", "netguard.if.out[")):
            want[it["itemid"]] = it
    series: dict[str, dict[str, list]] = {}
    for vtype in ("0", "3"):
        ids = [i for i, it in want.items() if it["value_type"] == vtype]
        if not ids:
            continue
        hist = await zbx.call(client, "history.get", {
            "history": int(vtype), "itemids": ids, "time_from": now - HISTORY_SECONDS,
            "output": ["itemid", "clock", "value"], "sortfield": "clock", "sortorder": "ASC", "limit": 20000})
        for h in hist:
            it = want[h["itemid"]]
            host = by_id[it["hostid"]]["host"]
            series.setdefault(host, {}).setdefault(it["key_"], []).append([int(h["clock"]), float(h["value"])])

    # Tổng hợp theo thiết bị
    out_hosts = []
    for d in DEVICES:
        h = next((x for x in hosts if x["host"] == d["host"]), None)
        if not h:
            out_hosts.append({**d, "status": "missing"}); continue
        vals = {it["key_"]: it for it in items if it["hostid"] == h["hostid"]}
        last = lambda k: _num(vals.get(k, {}).get("lastvalue"))  # noqa: E731
        ifaces = {}
        for k, it in vals.items():
            if k.startswith("netguard.if.status["):
                name = k[len("netguard.if.status["):-1]
                ifaces[name] = {"status": int(last(k) or 0),
                                "in": last(f"netguard.if.in[{name}]") or 0,
                                "out": last(f"netguard.if.out[{name}]") or 0}
        probs = [t for t in triggers if t["hosts"][0]["host"] == d["host"]]
        ping = last("icmpping")
        out_hosts.append({
            **d, "ip": h["interfaces"][0]["ip"] if h["interfaces"] else "",
            "snmp": h["interfaces"][0]["available"] if h["interfaces"] else "0",
            "status": "down" if ping == 0 else ("up" if ping == 1 else "unknown"),
            "severity": max((int(t["priority"]) for t in probs), default=0),
            "cpu": last("netguard.cpu.util"), "mem": last("netguard.mem.util"),
            "rtt_ms": round((last("icmppingsec") or 0) * 1000, 2), "loss": last("icmppingloss"),
            "onu_total": last("netguard.onu.total"), "onu_online": last("netguard.onu.online"),
            "uptime": last("netguard.uptime"), "descr": vals.get("netguard.sysdescr", {}).get("lastvalue", ""),
            "interfaces": dict(sorted(ifaces.items())),
            "series": {"cpu": series.get(d["host"], {}).get("netguard.cpu.util", []),
                       "mem": series.get(d["host"], {}).get("netguard.mem.util", [])},
        })

    hmap = {h["host"]: h for h in out_hosts}
    out_links = []
    for ln in LINKS:
        a, b = hmap.get(ln["a"], {}), hmap.get(ln["b"], {})
        ia = a.get("interfaces", {}).get(ln["a_if"], {})
        ib = b.get("interfaces", {}).get(ln["b_if"], {})
        down = a.get("status") == "down" or b.get("status") == "down" or ia.get("status") == 2 or ib.get("status") == 2
        sa = series.get(ln["a"], {})
        s_ab = sa.get(f"netguard.if.out[{ln['a_if']}]", [])
        s_ba = sa.get(f"netguard.if.in[{ln['a_if']}]", [])
        agg = lambda pts, f: f([v for _, v in pts]) if pts else 0  # noqa: E731
        out_links.append({**ln, "status": "down" if down else "up", "threshold": BW_THRESHOLD,
                          "a_to_b": ia.get("out", 0), "b_to_a": ia.get("in", 0),
                          "peak_a_to_b": agg(s_ab, max), "peak_b_to_a": agg(s_ba, max),
                          "avg_a_to_b": agg(s_ab, lambda v: sum(v) / len(v)),
                          "avg_b_to_a": agg(s_ba, lambda v: sum(v) / len(v)),
                          "series": {"a_to_b": s_ab, "b_to_a": s_ba}})

    problems = [{"host": t["hosts"][0]["host"], "name": t["description"], "severity": int(t["priority"]),
                 "eventid": (t.get("lastEvent") or {}).get("eventid"),
                 "since": int(t["lastchange"]),
                 "acked": (t.get("lastEvent") or {}).get("acknowledged") == "1"} for t in triggers]
    return {"time": now, "region": TOPOLOGY.get("region", {}), "hosts": out_hosts, "links": out_links,
            "problems": problems}


async def acknowledge(client: httpx.AsyncClient, eventid: str, message: str) -> dict:
    """Xác nhận sự cố trong Zabbix (dừng leo thang). action 6 = acknowledge + add message."""
    return await zbx.call(client, "event.acknowledge",
                          {"eventids": [eventid], "action": 6, "message": message[:2048]})
