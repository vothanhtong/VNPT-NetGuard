#!/usr/bin/env python3
"""Khởi tạo cấu hình Zabbix cho lab VNPT-NetGuard qua Zabbix API (Zabbix 7.0).

Tạo: template giám sát + trigger ngưỡng, nhóm & thiết bị, media type webhook,
gán media cho user, action gửi cảnh báo + leo thang + thông báo khôi phục.

    python3 zabbix/bootstrap.py          # tạo nếu chưa có
    python3 zabbix/bootstrap.py --reset  # xoá & tạo lại toàn bộ
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_env() -> dict:
    env = {}
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return {**env, **os.environ}


ENV = load_env()
API = ENV.get("ZBX_API_URL", "http://localhost:8080/api_jsonrpc.php")
USER, PASSWORD = ENV.get("ZBX_USER", "Admin"), ENV.get("ZBX_PASSWORD", "zabbix")
COMMUNITY = ENV.get("SNMP_COMMUNITY", "netguard")
GATEWAY_URL = ENV.get("GATEWAY_INTERNAL_URL", "http://alert-gateway:8000/webhook/zabbix")
GATEWAY_TOKEN = ENV.get("GATEWAY_TOKEN", "")
ESC_PERIOD = ENV.get("ESCALATION_PERIOD", "3m")

TEMPLATE = "NetGuard Lab Device by SNMP"
TEMPLATE_GROUP = "NetGuard/Templates"
HOST_GROUPS = {"core": "NetGuard/Core", "agg": "NetGuard/Aggregation", "access": "NetGuard/Access"}
TOPOLOGY = json.loads((ROOT / "lab" / "topology.json").read_text(encoding="utf-8"))
DEVICES = TOPOLOGY["devices"]   # nguồn duy nhất: lab/topology.json
MEDIA_TYPE = "NetGuard Gateway"
ACTION = "NetGuard - Gui canh bao su co"

OID_CPU = "1.3.6.1.4.1.8072.1.3.2.3.1.1.3.99.112.117"   # nsExtendOutput1Line."cpu"
OID_MEM = "1.3.6.1.4.1.8072.1.3.2.3.1.1.3.109.101.109"  # nsExtendOutput1Line."mem"
TEMPLATE_OLT = "NetGuard OLT GPON by SNMP"


def extend_oid(name: str) -> str:
    """OID nsExtendOutput1Line."<name>" của net-snmp extend."""
    return "1.3.6.1.4.1.8072.1.3.2.3.1.1." + ".".join([str(len(name))] + [str(ord(c)) for c in name])

# Zabbix constants
SNMP, SIMPLE, CALC = 20, 3, 15
FLOAT, CHAR, UINT = 0, 1, 3
SEV_WARNING, SEV_AVERAGE, SEV_HIGH, SEV_DISASTER = 2, 3, 4, 5


class Zabbix:
    def __init__(self, url: str):
        self.url, self.token, self.n = url, None, 0

    def call(self, method: str, params):
        self.n += 1
        body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": self.n}).encode()
        headers = {"Content-Type": "application/json-rpc"}
        if self.token and method not in ("apiinfo.version", "user.login"):
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.url, data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.loads(r.read())
        if "error" in res:
            raise RuntimeError(f"{method}: {res['error'].get('message')} {res['error'].get('data')}")
        return res["result"]

    def get_id(self, method: str, id_field: str, **filt) -> str | None:
        res = self.call(f"{method}.get", {"output": [id_field], "filter": filt})
        return res[0][id_field] if res else None


def step(msg: str) -> None:
    print(f"  • {msg}")


def wait_api(z: Zabbix) -> None:
    print(f"Đang chờ Zabbix API tại {API} ...")
    for _ in range(90):
        try:
            print(f"  Zabbix API version {z.call('apiinfo.version', [])}")
            return
        except (urllib.error.URLError, RuntimeError, ConnectionError, OSError):
            time.sleep(5)
    sys.exit("Không kết nối được Zabbix API. Kiểm tra 'docker compose ps'.")


def reset(z: Zabbix) -> None:
    print("Xoá cấu hình cũ ...")
    if aid := z.get_id("action", "actionid", name=ACTION):
        z.call("action.delete", [aid]); step("action")
    hosts = [h for d in DEVICES if (h := z.get_id("host", "hostid", host=d["host"]))]
    if hosts:
        z.call("host.delete", hosts); step(f"{len(hosts)} host")
    for t in (TEMPLATE_OLT, TEMPLATE):
        if tid := z.get_id("template", "templateid", host=t):
            z.call("template.delete", [tid]); step(f"template {t}")
    if mid := z.get_id("mediatype", "mediatypeid", name=MEDIA_TYPE):
        z.call("mediatype.delete", [mid]); step("media type")


def pp(*steps) -> list[dict]:
    return [{"type": t, "params": p, "error_handler": 0, "error_handler_params": ""} for t, p in steps]


def ensure_template(z: Zabbix) -> str:
    if tid := z.get_id("template", "templateid", host=TEMPLATE):
        step(f"template '{TEMPLATE}' đã tồn tại (dùng --reset để tạo lại)")
        return tid

    tgid = z.get_id("templategroup", "groupid", name=TEMPLATE_GROUP) or \
        z.call("templategroup.create", {"name": TEMPLATE_GROUP})["groupids"][0]

    tid = z.call("template.create", {
        "host": TEMPLATE, "groups": [{"groupid": tgid}],
        "description": "Template giám sát thiết bị mạng lab VNPT-NetGuard (ICMP + SNMP).",
        "macros": [
            {"macro": "{$CPU.UTIL.CRIT}", "value": "80", "description": "Ngưỡng CPU (%)"},
            {"macro": "{$MEM.UTIL.MAX}", "value": "85", "description": "Ngưỡng RAM (%)"},
            {"macro": "{$IF.BW.MAX}", "value": "50000000", "description": "Ngưỡng băng thông (bps)"},
            {"macro": "{$ICMP.LOSS.WARN}", "value": "20", "description": "Ngưỡng mất gói (%)"},
        ],
    })["templateids"][0]
    T = TEMPLATE
    step(f"template '{T}'")

    vm = z.call("valuemap.create", {"hostid": tid, "name": "IF-MIB::ifOperStatus", "mappings": [
        {"value": str(k), "newvalue": v} for k, v in
        {1: "up", 2: "down", 3: "testing", 4: "unknown", 5: "dormant", 6: "notPresent", 7: "lowerLayerDown"}.items()
    ]})["valuemapids"][0]

    def item(**kw):
        return z.call("item.create", {"hostid": tid, **kw})["itemids"][0]

    tag = lambda c: [{"tag": "component", "value": c}]  # noqa: E731
    item(name="ICMP: Trạng thái kết nối", key_="icmpping", type=SIMPLE, value_type=UINT, delay="20s", tags=tag("network"))
    item(name="ICMP: Tỉ lệ mất gói", key_="icmppingloss", type=SIMPLE, value_type=FLOAT, units="%", delay="20s", tags=tag("network"))
    item(name="ICMP: Thời gian phản hồi", key_="icmppingsec", type=SIMPLE, value_type=FLOAT, units="s", delay="20s", tags=tag("network"))
    item(name="Tên thiết bị (sysName)", key_="netguard.sysname", type=SNMP, snmp_oid="1.3.6.1.2.1.1.5.0", value_type=CHAR, delay="1h", tags=tag("system"))
    item(name="Mô tả thiết bị (sysDescr)", key_="netguard.sysdescr", type=SNMP, snmp_oid="1.3.6.1.2.1.1.1.0", value_type=CHAR, delay="1h", tags=tag("system"))
    item(name="Thời gian hoạt động (uptime)", key_="netguard.uptime", type=SNMP, snmp_oid="1.3.6.1.2.1.1.3.0", value_type=FLOAT, units="uptime", delay="1m",
         preprocessing=pp((1, "0.01")), tags=tag("system"))
    item(name="CPU sử dụng", key_="netguard.cpu.util", type=SNMP, snmp_oid=OID_CPU, value_type=FLOAT, units="%", delay="30s", tags=tag("cpu"))
    item(name="RAM sử dụng", key_="netguard.mem.util", type=SNMP, snmp_oid=OID_MEM, value_type=FLOAT, units="%", delay="30s", tags=tag("memory"))
    step("items: ICMP, sysName, uptime, CPU, RAM")

    trig = lambda **kw: z.call("trigger.create", kw)["triggerids"][0]  # noqa: E731
    t_down = trig(description="Thiết bị {HOST.NAME} mất kết nối (không phản hồi ICMP)",
                  expression=f"max(/{T}/icmpping,#3)=0", priority=SEV_DISASTER,
                  tags=[{"tag": "scope", "value": "availability"}])
    dep = [{"triggerid": t_down}]   # tương quan: thiết bị down thì không báo các lỗi con
    trig(description="Mất gói ICMP cao trên {HOST.NAME}", opdata="Loss: {ITEM.LASTVALUE1}",
         expression=f"min(/{T}/icmppingloss,2m)>{{$ICMP.LOSS.WARN}}", priority=SEV_WARNING, dependencies=dep)
    trig(description="CPU {HOST.NAME} vượt ngưỡng {$CPU.UTIL.CRIT}%", opdata="CPU: {ITEM.LASTVALUE1}",
         expression=f"min(/{T}/netguard.cpu.util,1m)>{{$CPU.UTIL.CRIT}}", priority=SEV_HIGH, dependencies=dep,
         tags=[{"tag": "scope", "value": "performance"}])
    trig(description="RAM {HOST.NAME} vượt ngưỡng {$MEM.UTIL.MAX}%", opdata="RAM: {ITEM.LASTVALUE1}",
         expression=f"min(/{T}/netguard.mem.util,1m)>{{$MEM.UTIL.MAX}}", priority=SEV_AVERAGE, dependencies=dep,
         tags=[{"tag": "scope", "value": "performance"}])
    step("triggers: mất kết nối, mất gói, CPU, RAM (có dependency)")

    rule = z.call("discoveryrule.create", {
        "hostid": tid, "name": "Tự động phát hiện interface", "key_": "netguard.if.discovery",
        "type": SNMP, "snmp_oid": "discovery[{#IFNAME},1.3.6.1.2.1.2.2.1.2]", "delay": "2m",
        "filter": {"evaltype": 0, "conditions": [{"macro": "{#IFNAME}", "value": "^eth[0-9]+$", "operator": 8}]},
    })["itemids"][0]

    def proto(**kw):
        return z.call("itemprototype.create", {"hostid": tid, "ruleid": rule, "type": SNMP, "delay": "30s",
                                               "tags": tag("interface"), **kw})["itemids"][0]

    proto(name="Interface {#IFNAME}: Trạng thái", key_="netguard.if.status[{#IFNAME}]",
          snmp_oid="1.3.6.1.2.1.2.2.1.8.{#SNMPINDEX}", value_type=UINT, valuemapid=vm)
    proto(name="Interface {#IFNAME}: Lưu lượng vào", key_="netguard.if.in[{#IFNAME}]",
          snmp_oid="1.3.6.1.2.1.31.1.1.1.6.{#SNMPINDEX}", value_type=UINT, units="bps", preprocessing=pp((10, ""), (1, "8")), delay="10s")
    proto(name="Interface {#IFNAME}: Lưu lượng ra", key_="netguard.if.out[{#IFNAME}]",
          snmp_oid="1.3.6.1.2.1.31.1.1.1.10.{#SNMPINDEX}", value_type=UINT, units="bps", preprocessing=pp((10, ""), (1, "8")), delay="10s")

    tproto = lambda **kw: z.call("triggerprototype.create", {"dependencies": dep, **kw})  # noqa: E731
    tproto(description="Interface {#IFNAME} trên {HOST.NAME} bị DOWN", opdata="Status: {ITEM.LASTVALUE1}",
           expression=f"last(/{T}/netguard.if.status[{{#IFNAME}}])=2", priority=SEV_HIGH,
           tags=[{"tag": "scope", "value": "availability"}, {"tag": "interface", "value": "{#IFNAME}"}])
    tproto(description="Băng thông interface {#IFNAME} trên {HOST.NAME} vượt ngưỡng",
           opdata="In: {ITEM.LASTVALUE1} / Out: {ITEM.LASTVALUE2}",
           expression=(f"avg(/{T}/netguard.if.in[{{#IFNAME}}],1m)>{{$IF.BW.MAX}} or "
                       f"avg(/{T}/netguard.if.out[{{#IFNAME}}],1m)>{{$IF.BW.MAX}}"),
           priority=SEV_AVERAGE, tags=[{"tag": "scope", "value": "capacity"}, {"tag": "interface", "value": "{#IFNAME}"}])
    step("LLD interface + trigger prototypes: if down, băng thông")
    return tid


def ensure_olt_template(z: Zabbix) -> str:
    """Lớp truy nhập GPON: OLT báo tổng ONU và ONU online; mất nhiều ONU = nghi đứt cáp quang/splitter."""
    if tid := z.get_id("template", "templateid", host=TEMPLATE_OLT):
        step(f"template '{TEMPLATE_OLT}' đã tồn tại"); return tid
    tgid = z.get_id("templategroup", "groupid", name=TEMPLATE_GROUP)
    tid = z.call("template.create", {
        "host": TEMPLATE_OLT, "groups": [{"groupid": tgid}],
        "description": "Giám sát lớp GPON phía dưới OLT (ONU/ONT khách hàng).",
        "macros": [{"macro": "{$ONU.ONLINE.MIN}", "value": "80", "description": "Tỉ lệ ONU online tối thiểu (%)"}],
    })["templateids"][0]
    T = TEMPLATE_OLT
    tag = [{"tag": "component", "value": "gpon"}]
    z.call("item.create", {"hostid": tid, "name": "GPON: Tổng số ONU khai báo", "key_": "netguard.onu.total", "type": SNMP,
                           "snmp_oid": extend_oid("onutotal"), "value_type": UINT, "delay": "5m", "tags": tag})
    z.call("item.create", {"hostid": tid, "name": "GPON: Số ONU đang online", "key_": "netguard.onu.online", "type": SNMP,
                           "snmp_oid": extend_oid("onuonline"), "value_type": UINT, "delay": "30s", "tags": tag})
    z.call("trigger.create", {
        "description": "Mất kết nối ONU hàng loạt trên {HOST.NAME} (nghi đứt cáp quang / hỏng splitter)",
        "opdata": "Online: {ITEM.LASTVALUE1}/{ITEM.LASTVALUE2}",
        "expression": f"last(/{T}/netguard.onu.online)<last(/{T}/netguard.onu.total)*{{$ONU.ONLINE.MIN}}/100",
        "priority": SEV_HIGH, "tags": [{"tag": "scope", "value": "access"}]})
    step(f"template '{T}': ONU total/online + trigger mất ONU hàng loạt")
    return tid


def ensure_manual_close(z: Zabbix, tids: list[str]) -> None:
    """Cho phép đóng sự cố bằng tay (nút "Đã khắc phục sự cố" trên NOC Dashboard).
    Chạy cả với template đã có sẵn. Host nhận ngay theo template; trigger cổng (LLD)
    nhận khi Zabbix chạy lại discovery (tối đa 2 phút)."""
    n = 0
    for kind, idf in (("trigger", "triggerid"), ("triggerprototype", "triggerid")):
        for t in z.call(f"{kind}.get", {"templateids": tids, "output": [idf, "manual_close"], "inherited": False}):
            if str(t["manual_close"]) != "1":
                z.call(f"{kind}.update", {idf: t[idf], "manual_close": 1})
                n += 1
    step(f"cho phép đóng sự cố bằng tay ({n} trigger cập nhật)")


def cleanup_stale_hosts(z: Zabbix) -> None:
    """Xoá host của mô hình cũ (thuộc nhóm NetGuard/* nhưng không còn trong topology)."""
    groups = z.call("hostgroup.get", {"output": ["groupid"], "search": {"name": "NetGuard/"}, "startSearch": True})
    if not groups:
        return
    keep = {d["host"] for d in DEVICES}
    stale = [h for h in z.call("host.get", {"output": ["hostid", "host"], "groupids": [g["groupid"] for g in groups]})
             if h["host"] not in keep]
    if stale:
        z.call("host.delete", [h["hostid"] for h in stale])
        step("xoá host cũ: " + ", ".join(h["host"] for h in stale))


def group_id(z: Zabbix, name: str) -> str:
    return z.get_id("hostgroup", "groupid", name=name) or z.call("hostgroup.create", {"name": name})["groupids"][0]


def ensure_hosts(z: Zabbix, tid: str, olt_tid: str) -> None:
    cleanup_stale_hosts(z)
    for d in DEVICES:
        name, ip, layer = d["host"], d["ip"], d["layer"]
        groups = [{"groupid": group_id(z, HOST_GROUPS[layer])}, {"groupid": group_id(z, f"NetGuard/Khu vực {d['area']}")}]
        templates = [{"templateid": tid}] + ([{"templateid": olt_tid}] if d.get("onu_total") else [])
        inventory = {"type": d["role"], "site_address_a": d["address"], "location": d["site"],
                     "location_lat": str(d["lat"]), "location_lon": str(d["lon"])}
        if hid := z.get_id("host", "hostid", host=name):
            z.call("host.update", {"hostid": hid, "inventory_mode": 0, "inventory": inventory, "groups": groups,
                                   "templates": templates, "description": f"{d['role']} – {d['site']}"})
            step(f"host {name} đã tồn tại (cập nhật)"); continue
        z.call("host.create", {
            "host": name, "description": f"{d['role']} – {d['site']}",
            "groups": groups, "templates": templates,
            "interfaces": [{"type": 2, "main": 1, "useip": 1, "ip": ip, "dns": "", "port": "161",
                            "details": {"version": 2, "bulk": 1, "community": "{$SNMP_COMMUNITY}"}}],
            "macros": [{"macro": "{$SNMP_COMMUNITY}", "value": COMMUNITY}],
            "tags": [{"tag": "layer", "value": layer}, {"tag": "area", "value": d["area"]}, {"tag": "site", "value": d["site"]}],
            "inventory_mode": 0, "inventory": inventory,
        })
        step(f"host {name} ({ip}) – {d['role']} @ {d['site']}")


def ensure_mediatype(z: Zabbix) -> str:
    params = {
        "url": GATEWAY_URL, "token": GATEWAY_TOKEN,
        "event_id": "{EVENT.ID}", "status": "{EVENT.STATUS}",
        "severity": "{EVENT.NSEVERITY}", "severity_name": "{EVENT.SEVERITY}",
        "host": "{HOST.NAME}", "host_ip": "{HOST.IP}", "trigger": "{EVENT.NAME}", "opdata": "{EVENT.OPDATA}",
        "event_time": "{EVENT.DATE} {EVENT.TIME}",
        "recovery_time": "{EVENT.RECOVERY.DATE} {EVENT.RECOVERY.TIME}", "duration": "{EVENT.DURATION}",
        "interface": "{EVENT.TAGS.interface}",
        "subject": "{ALERT.SUBJECT}", "message": "{ALERT.MESSAGE}",
    }
    body = {
        "name": MEDIA_TYPE, "type": 4, "status": 0, "timeout": "15s",
        "script": (ROOT / "zabbix" / "netguard-webhook.js").read_text(encoding="utf-8"),
        "parameters": [{"name": k, "value": v} for k, v in params.items()],
        "description": "Gửi sự kiện sang VNPT-NetGuard Alert Gateway (Telegram/Email/SMS).",
        "message_templates": [
            {"eventsource": 0, "recovery": 0, "subject": "Problem: {EVENT.NAME}",
             "message": "Sự cố {EVENT.NAME} trên {HOST.NAME} lúc {EVENT.TIME} {EVENT.DATE}"},
            {"eventsource": 0, "recovery": 1, "subject": "Resolved: {EVENT.NAME}",
             "message": "Đã khắc phục {EVENT.NAME} trên {HOST.NAME} sau {EVENT.DURATION}"},
        ],
    }
    if mid := z.get_id("mediatype", "mediatypeid", name=MEDIA_TYPE):
        z.call("mediatype.update", {"mediatypeid": mid, **body}); step("media type webhook (cập nhật)")
    else:
        mid = z.call("mediatype.create", body)["mediatypeids"][0]; step("media type webhook")

    admin = z.call("user.get", {"output": ["userid"], "filter": {"username": USER}})[0]["userid"]
    z.call("user.update", {"userid": admin, "medias": [
        {"mediatypeid": mid, "sendto": "noc", "active": 0, "severity": 63, "period": "1-7,00:00-24:00"}]})
    step(f"gán media cho user {USER}")
    return mid


def ensure_action(z: Zabbix, mid: str) -> None:
    if aid := z.get_id("action", "actionid", name=ACTION):
        z.call("action.delete", [aid])
    admin = z.call("user.get", {"output": ["userid"], "filter": {"username": USER}})[0]["userid"]
    z.call("action.create", {
        "name": ACTION, "eventsource": 0, "status": 0, "esc_period": ESC_PERIOD,
        "filter": {"evaltype": 0, "conditions": []},
        "operations": [
            {   # Bước 1: gửi ngay
                "operationtype": 0, "esc_step_from": 1, "esc_step_to": 1,
                "opmessage": {"default_msg": 1, "mediatypeid": mid},
                "opmessage_usr": [{"userid": admin}],
            },
            {   # Bước 2: sau ESC_PERIOD nếu chưa ACK -> leo thang
                "operationtype": 0, "esc_step_from": 2, "esc_step_to": 2, "evaltype": 0,
                "opconditions": [{"conditiontype": 14, "operator": 0, "value": "0"}],
                "opmessage": {"default_msg": 0, "mediatypeid": mid,
                              "subject": "[ESCALATION] {EVENT.NAME}",
                              "message": "Sự cố chưa được xác nhận sau " + ESC_PERIOD + ". Leo thang trưởng ca."},
                "opmessage_usr": [{"userid": admin}],
            },
        ],
        "recovery_operations": [{"operationtype": 11, "opmessage": {"default_msg": 1}}],
    })
    step(f"action '{ACTION}' (gửi ngay → leo thang sau {ESC_PERIOD} nếu chưa ACK → báo khôi phục)")


def main() -> None:
    if GATEWAY_TOKEN in ("", "doi-chuoi-bi-mat-nay"):
        sys.exit("GATEWAY_TOKEN trong .env đang trống hoặc là giá trị mẫu: gateway sẽ từ chối mọi cảnh báo.\n"
                 "Chạy `make token` để tạo token mới và cập nhật cả gateway lẫn Zabbix.")
    z = Zabbix(API)
    wait_api(z)
    z.token = z.call("user.login", {"username": USER, "password": PASSWORD})
    if "--reset" in sys.argv:
        reset(z)
    print("Cấu hình Zabbix ...")
    tid = ensure_template(z)
    olt_tid = ensure_olt_template(z)
    ensure_manual_close(z, [tid, olt_tid])
    ensure_hosts(z, tid, olt_tid)
    if zid := z.get_id("host", "hostid", host="Zabbix server"):
        z.call("host.update", {"hostid": zid, "status": 1})   # host mặc định không có agent -> tắt để tránh cảnh báo thừa
        step("tắt host mặc định 'Zabbix server'")
    mid = ensure_mediatype(z)
    ensure_action(z, mid)
    print("Hoàn tất. Mở http://localhost:8080 (Admin/zabbix) → Monitoring → Hosts.")


if __name__ == "__main__":
    main()
