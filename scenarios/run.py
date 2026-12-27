#!/usr/bin/env python3
"""Chạy kịch bản thử nghiệm (mục 6.3.6 của báo cáo) và đo thời gian phát hiện / nhận cảnh báo.

    python3 scenarios/run.py list
    python3 scenarios/run.py device-down            # KB1 + KB5 (khôi phục)
    python3 scenarios/run.py if-down --hold 240     # giữ sự cố 4 phút để thấy leo thang
    python3 scenarios/run.py all

Kết quả được ghi thêm vào results/ket-qua-thu-nghiem.csv
"""
import argparse
import csv
import json
import shlex
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

GATEWAY = "http://localhost:8000"
RESULTS = Path(__file__).resolve().parents[1] / "results" / "ket-qua-thu-nghiem.csv"


def sh(cmd: str | list[str], check: bool = True) -> str:
    """Chạy lệnh KHÔNG qua shell. Chuỗi hằng được tách bằng shlex; lệnh có giá trị lấy từ
    container (tên interface...) phải truyền dạng list để giá trị đó luôn là MỘT tham số:
    container bị chiếm quyền có thể đặt tên interface là `$(lệnh)` (hợp lệ trong Linux),
    trước đây shell trên máy host sẽ thực thi nó."""
    args = shlex.split(cmd) if isinstance(cmd, str) else cmd
    r = subprocess.run(args, capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"Lỗi lệnh: {shlex.join(args)}\n{r.stderr}")
    return r.stdout.strip()


def iface_by_ip(container: str, prefix: str) -> str:
    out = sh(["docker", "exec", container, "ip", "-o", "-4", "addr", "show"])
    for line in out.splitlines():
        if f" {prefix}" in line:
            return line.split()[1].split("@")[0]
    sys.exit(f"Không tìm thấy interface {prefix}* trên {container}")


# Kịch bản theo mô hình Nha Trang – Ninh Hòa – Vạn Giã (lab/topology.json)
def link_set(host: str, iface: str, state: str) -> str:
    return sh(["docker", "exec", host, "ip", "link", "set", iface, state])


def if_down():   # cổng agg-nh01 → trạm lân cận Ninh Diêm
    link_set("agg-nh01", iface_by_ip("agg-nh01", "10.20.7."), "down")


def if_up():
    link_set("agg-nh01", iface_by_ip("agg-nh01", "10.20.7."), "up")


def port(host: str, prefix: str, state: str):
    """Bật/tắt cổng của host nằm trên đường truyền có dải IP prefix (xem docker-compose.yml)."""
    return lambda: link_set(host, iface_by_ip(host, prefix), state)


SCENARIOS = {
    "device-down": {
        "title": "KB1: Thiết bị mất kết nối (OLT Vạn Giã down)",
        "host": "olt-vg01", "match": "mất kết nối",
        "start": lambda: sh("docker stop -t 1 olt-vg01"),
        "stop": lambda: sh("docker start olt-vg01"),
    },
    "if-down": {
        "title": "KB2: Cổng POP Ninh Hòa → trạm Ninh Diêm bị down",
        "host": "agg-nh01", "match": "DOWN",
        "start": if_down, "stop": if_up,
    },
    "bts-link": {
        "title": "KB2b: Đứt cổng MAN-E Ninh Hòa → trạm BTS (vô tuyến)",
        "host": "agg-nh01", "match": "DOWN",
        "start": port("agg-nh01", "10.20.10.", "down"), "stop": port("agg-nh01", "10.20.10.", "up"),
    },
    "uplink-down": {
        "title": "KB2c: Đứt uplink MAN-E Ninh Hòa → Core (mất cả nhánh Ninh Hòa, Vạn Giã)",
        "host": "agg-nh01", "match": "DOWN",
        "start": port("agg-nh01", "10.20.2.", "down"), "stop": port("agg-nh01", "10.20.2.", "up"),
    },
    "bandwidth": {
        "title": "KB3: Băng thông POP Nha Trang → OLT vượt ngưỡng (80 Mbps)",
        "host": None, "match": "Băng thông",
        "start": lambda: sh("docker exec -d agg-nt01 iperf3 -c 10.20.4.3 --fq-rate 80M -t 900"),
        "stop": lambda: sh("docker exec agg-nt01 pkill -f 'fq-rate 80M'", check=False),
    },
    "cpu": {
        "title": "KB4a: CPU Core Nha Trang tăng cao (stress-ng)",
        "host": "core-nt01", "match": "CPU",
        "start": lambda: sh("docker exec -d core-nt01 stress-ng --cpu 1 --timeout 900s"),
        "stop": lambda: sh("docker exec core-nt01 pkill stress-ng", check=False),
    },
    "mem": {
        "title": "KB4b: RAM Core Nha Trang tăng cao (stress-ng)",
        "host": "core-nt01", "match": "RAM",
        "start": lambda: sh("docker exec -d core-nt01 stress-ng --vm 1 --vm-bytes 230M --vm-keep --timeout 900s"),
        "stop": lambda: sh("docker exec core-nt01 pkill stress-ng", check=False),
    },
    "fiber-cut": {
        "title": "KB6: Đứt cáp quang sau OLT Ninh Hòa (40/96 ONU mất kết nối)",
        "host": "olt-nh01", "match": "ONU",
        "start": lambda: sh("docker exec olt-nh01 sh -c 'echo 40 > /tmp/onu_offline'"),
        "stop": lambda: sh("docker exec olt-nh01 sh -c 'echo 0 > /tmp/onu_offline'"),
    },
}


def events(since: float, status: str) -> list[dict]:
    q = urllib.parse.urlencode({"since": since, "status": status, "limit": 200})
    with urllib.request.urlopen(f"{GATEWAY}/api/events?{q}", timeout=10) as r:
        return json.loads(r.read())


def wait_event(since: float, status: str, pred, timeout: int) -> dict | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        for e in reversed(events(since, status)):
            if pred(e):
                time.sleep(3)  # chờ các kênh gửi xong rồi đọc lại
                return next(x for x in events(since, status) if x["id"] == e["id"])
        print(".", end="", flush=True)
        time.sleep(3)
    return None


def latency(e: dict, ch: str, t0: float) -> str:
    for d in e["deliveries"]:
        if d["channel"] == ch and d["status"] == "ok":
            return f"{d['sent_at'] - t0:.1f}"
    return "-"


def run(key: str, hold: int, timeout: int) -> dict:
    sc = SCENARIOS[key]
    print(f"\n=== {sc['title']} ===")
    t0 = time.time()
    sc["start"]()
    print(f"[{datetime.now():%H:%M:%S}] Đã tạo sự cố, chờ cảnh báo", end="")

    def is_match(e):
        return (sc["host"] in (None, e["host"])) and sc["match"].lower() in e["trigger"].lower() \
            and not e["is_escalation"]

    prob = wait_event(t0 - 1, "PROBLEM", is_match, timeout)
    row = {"thoi_diem": datetime.fromtimestamp(t0).isoformat(timespec="seconds"), "kich_ban": sc["title"]}
    if not prob:
        print("\n  ✗ Không nhận được cảnh báo trong thời gian chờ")
        sc["stop"]()
        return {**row, "ket_qua": "KHÔNG PHÁT HIỆN"}

    row.update(thiet_bi=prob["host"], canh_bao=prob["trigger"], muc_do=prob["level"],
               phat_hien_s=f"{prob['received_at'] - t0:.1f}",
               telegram_s=latency(prob, "telegram", t0), email_s=latency(prob, "email", t0),
               sms_s=latency(prob, "sms", t0))
    print(f"\n  ✓ [{prob['level']}] {prob['host']}: {prob['trigger']}")
    print(f"    Phát hiện sau {row['phat_hien_s']}s · Telegram {row['telegram_s']}s · "
          f"Email {row['email_s']}s · SMS {row['sms_s']}s")

    if hold:
        print(f"  Giữ sự cố {hold}s (để thử leo thang) ...")
        time.sleep(hold)

    t1 = time.time()
    sc["stop"]()
    print(f"[{datetime.now():%H:%M:%S}] Đã khôi phục, chờ thông báo RESOLVED", end="")
    rec = wait_event(t1 - 1, "RESOLVED", lambda e: e["event_id"] == prob["event_id"], timeout)
    row["khoi_phuc_s"] = f"{rec['received_at'] - t1:.1f}" if rec else "-"
    row["ket_qua"] = "ĐẠT" if rec else "KHÔNG NHẬN RECOVERY"
    print(f"\n  {'✓' if rec else '✗'} Recovery sau {row['khoi_phuc_s']}s")
    return row


def save(rows: list[dict]) -> None:
    RESULTS.parent.mkdir(exist_ok=True)
    cols = ["thoi_diem", "kich_ban", "thiet_bi", "canh_bao", "muc_do", "phat_hien_s",
            "telegram_s", "email_s", "sms_s", "khoi_phuc_s", "ket_qua"]
    new = not RESULTS.exists()
    with RESULTS.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, restval="-")
        if new:
            w.writeheader()
        w.writerows(rows)
    print(f"\nĐã ghi kết quả vào {RESULTS}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario", choices=[*SCENARIOS, "all", "list"])
    ap.add_argument("--hold", type=int, default=0, help="giữ sự cố N giây trước khi khôi phục")
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args()

    if a.scenario == "list":
        for k, v in SCENARIOS.items():
            print(f"  {k:12} {v['title']}")
        return
    keys = list(SCENARIOS) if a.scenario == "all" else [a.scenario]
    rows = []
    for k in keys:
        rows.append(run(k, a.hold, a.timeout))
        if len(keys) > 1:
            time.sleep(30)
    save(rows)


if __name__ == "__main__":
    main()
