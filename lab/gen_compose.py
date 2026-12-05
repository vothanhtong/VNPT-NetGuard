#!/usr/bin/env python3
"""Sinh phần thiết bị mạng trong docker-compose.yml từ lab/topology.json.

    python3 lab/gen_compose.py

Mỗi link trong topology = 1 mạng Docker /29 riêng (10.20.<n>.0/29):
đầu a = .2, đầu b = .3, tên interface đúng như topology (eth1, eth2...).
Đầu a phát lưu lượng nền sang đầu b (mô phỏng traffic khách hàng).
"""
import json
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "docker-compose.yml"
BEGIN, END = "  # >>> DEVICES (sinh tự động bởi lab/gen_compose.py – không sửa tay)", "  # <<< DEVICES"
NBEGIN, NEND = "  # >>> LINKS (sinh tự động)", "  # <<< LINKS"


def ascii_(s: str) -> str:
    s = s.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def main() -> None:
    topo = json.loads((ROOT / "lab" / "topology.json").read_text(encoding="utf-8"))
    links = topo["links"]
    nets = {ln["id"]: f"10.20.{i + 1}" for i, ln in enumerate(links)}

    svc = []
    for idx, d in enumerate(topo["devices"]):
        h = d["host"]
        ifaces = [("mgmt", d["ip"], "eth0", "mạng quản lý")]
        bg = []
        for ln in links:
            if ln["a"] == h:
                ifaces.append((f"l_{ln['id']}", f"{nets[ln['id']]}.2", ln["a_if"], f"→ {ln['b']}"))
                bg.append(f"{nets[ln['id']]}.3")
            elif ln["b"] == h:
                ifaces.append((f"l_{ln['id']}", f"{nets[ln['id']]}.3", ln["b_if"], f"uplink → {ln['a']}"))
        lines = [f"  {h}:", "    <<: *device"]
        if idx == 0:
            lines += ["    build: ./lab/device", "    pull_policy: build"]
        lines += [f"    container_name: {h}", f"    hostname: {h}", "    environment:", "      <<: *device-env",
                  f"      DEVICE_NAME: {h}", f"      DEVICE_ROLE: {d['role']}",
                  f"      DEVICE_LOCATION: {ascii_(d['site'] + ' - ' + d['address'])}"]
        if bg:
            lines.append(f"      BG_TRAFFIC_TO: {','.join(bg)}")
        if d.get("onu_total"):
            lines.append(f"      ONU_TOTAL: \"{d['onu_total']}\"")
        lines.append("    networks:")
        for net, ip, ifname, note in sorted(ifaces, key=lambda x: x[2]):
            lines.append(f"      {net}: {{ ipv4_address: {ip}, interface_name: {ifname} }}   # {note}")
        svc.append("\n".join(lines))

    netdefs = [f"  l_{ln['id']}:   # {ln['name']}\n    internal: true\n    ipam: {{ config: [{{ subnet: {nets[ln['id']]}.0/29 }}] }}"
               for ln in links]

    text = COMPOSE.read_text(encoding="utf-8")
    a, b = text.index(BEGIN), text.index(END)
    text = text[:a] + BEGIN + "\n" + "\n\n".join(svc) + "\n" + text[b:]
    a, b = text.index(NBEGIN), text.index(NEND)
    text = text[:a] + NBEGIN + "\n" + "\n".join(netdefs) + "\n" + text[b:]
    COMPOSE.write_text(text, encoding="utf-8")
    print(f"Đã sinh {len(svc)} thiết bị, {len(links)} đường truyền vào docker-compose.yml")


if __name__ == "__main__":
    main()
