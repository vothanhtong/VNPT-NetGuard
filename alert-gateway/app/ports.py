"""Cổng nào nối tới thiết bị nào, và đứt cổng đó thì ảnh hưởng tới đâu.

Đọc từ lab/topology.json (cùng nguồn với NOC Dashboard), để tin cảnh báo ghi rõ
"cổng eth3 → asw-nd01" và số thiết bị, thuê bao bị mất kết nối, thay vì chỉ "eth3 DOWN".
"""
import re
from collections import deque

from .topology import DEVICE_BY_HOST as DEV
from .topology import LINKS

# (thiết bị, cổng) -> (thiết bị đầu xa, cổng đầu xa, đường truyền, hướng)
#   hướng "down": cổng xuống thiết bị lớp dưới · "up": cổng uplink lên lớp trên
PEER: dict[tuple[str, str], tuple[str, str, dict, str]] = {}
CHILDREN: dict[str, list[str]] = {}
for _ln in LINKS:
    PEER[(_ln["a"], _ln["a_if"])] = (_ln["b"], _ln["b_if"], _ln, "down")
    PEER[(_ln["b"], _ln["b_if"])] = (_ln["a"], _ln["a_if"], _ln, "up")
    CHILDREN.setdefault(_ln["a"], []).append(_ln["b"])

_IF_RE = re.compile(r"interface (eth\d+)\b", re.IGNORECASE)


def subtree(host: str) -> list[str]:
    """Thiết bị và mọi thiết bị phía dưới nó (mất uplink thì cả nhánh mất kết nối).
    BFS với set đã thăm: O(n) thay vì O(n²); giữ thứ tự gặp để mô tả ổn định."""
    out: list[str] = []
    seen: set[str] = set()
    todo = deque([host])
    while todo:
        h = todo.popleft()
        if h in seen:
            continue
        seen.add(h)
        out.append(h)
        todo.extend(CHILDREN.get(h, []))
    return out


def iface_of(trigger: str, tag: str = "") -> str:
    """Tên cổng: lấy từ tag 'interface' của sự kiện Zabbix, nếu không có thì đọc từ tên trigger."""
    if tag and not tag.startswith(("*", "{")):
        return tag
    m = _IF_RE.search(trigger or "")
    return m.group(1) if m else ""


def peer(host: str, ifname: str) -> dict | None:
    if ifname == "eth0":
        return {"peer": None, "direction": "mgmt", "label": "cổng quản lý (mạng NMS)"}
    p = PEER.get((host, ifname))
    if not p:
        return None
    other, other_if, ln, direction = p
    d = DEV.get(other, {})
    return {"peer": other, "peer_if": other_if, "link": ln["name"], "direction": direction,
            "label": f"{'uplink ' if direction == 'up' else ''}→ {other} ({d.get('role', '')}, {d.get('site', '')})"}


def impact(hosts: list[str]) -> tuple[str, str]:
    """(mô tả đầy đủ, mô tả ngắn cho SMS) của nhóm thiết bị bị mất kết nối."""
    devs = [DEV[h] for h in hosts if h in DEV]
    if not devs:
        return "", ""
    onu = sum(d.get("onu_total", 0) for d in devs)
    bts = sum(1 for d in devs if d.get("icon") == "bts")
    full = [f"{len(devs)} thiết bị ({', '.join(d['host'] for d in devs)})"]
    short = [f"{len(devs)} thiết bị"]
    if onu:
        full.append(f"{onu} thuê bao FTTH")
        short.append(f"{onu} FTTH")
    if bts:
        full.append(f"{bts} trạm BTS (thuê bao di động)")
        short.append(f"{bts} BTS")
    return " · ".join(full), ", ".join(short)


def describe(host: str, trigger: str, tag: str = "") -> dict:
    """Thông tin bổ sung cho một cảnh báo.

    Cổng DOWN  -> port, peer, label, impact, short
    Băng thông -> port, peer, label (không có impact vì tuyến vẫn chạy)
    Thiết bị mất kết nối -> impact, short (cả nhánh phía dưới)
    """
    ifname = iface_of(trigger, tag)
    is_down = "DOWN" in (trigger or "")
    if ifname:
        p = peer(host, ifname) or {"peer": None, "direction": "", "label": ""}
        info = {"port": ifname, **p}
        if is_down and p.get("peer"):
            cut = subtree(p["peer"]) if p["direction"] == "down" else subtree(host)
            info["impact"], info["short"] = impact(cut)
        return info
    if "mất kết nối" in (trigger or "").lower() and "ONU" not in trigger:
        full, short = impact(subtree(host))
        return {"impact": full, "short": short}
    return {}
