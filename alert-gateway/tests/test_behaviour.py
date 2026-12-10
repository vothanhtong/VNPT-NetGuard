"""Hồi quy hành vi: chạy gateway thật qua tests/harness.py rồi so với golden
được chụp từ code TRƯỚC refactor (tests/golden/golden.json).

Cập nhật golden khi thay đổi hành vi có chủ đích:  UPDATE_GOLDEN=1 pytest
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden" / "golden.json"


def run(mode: str) -> dict:
    out = subprocess.run([sys.executable, str(HERE / "harness.py"), mode],
                         capture_output=True, text=True, timeout=120, cwd=HERE.parent)
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(out.stdout)


def normalise(g: dict) -> dict:
    """Các kênh của MỘT sự kiện được gửi song song, nên thứ tự hoàn thành giữa
    chúng là ngẫu nhiên: so sánh theo tập hợp, còn thứ tự giữa các sự kiện giữ nguyên."""
    g = json.loads(json.dumps(g))
    g["outbox"] = sorted(json.dumps(o, sort_keys=True, ensure_ascii=False) for o in g["outbox"])
    for key in ("events", "events_filtered"):
        for e in g["api"][key]:
            e["deliveries"].sort(key=lambda d: d["channel"])
    for a in g["noc"]["alerts"]:
        a["deliveries"].sort(key=lambda d: d["channel"])
    html = g["api"]["alerts_html"]
    g["api"]["alerts_html"] = sorted(html.split("<tr"))
    return g


def test_golden_behaviour_unchanged():
    got = run("golden")
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True))
        pytest.skip("golden updated")
    want = json.loads(GOLDEN.read_text())
    a, b = normalise(got), normalise(want)
    for section in b:  # so từng phần để thông báo lỗi dễ đọc
        assert a.get(section) == b[section], f"khác biệt ở '{section}'"
    assert a == b


def test_resolved_during_problem_delivery_is_still_notified():
    """Trước refactor: RESOLVED tới khi tin PROBLEM còn đang gửi -> bị đánh dấu
    'not-notified' và trực ca KHÔNG nhận tin khắc phục."""
    r = run("race")
    channels = sorted(line.split(":")[0] for line in r["outbox"])
    assert channels == ["email", "email", "sms", "sms", "telegram", "telegram"], r
    resolved = next(e for e in r["events"] if e[0] == "RESOLVED")
    assert resolved == ["RESOLVED", None, 3]


def test_noc_dashboards_share_one_zabbix_fetch():
    """Trước refactor: 10 màn hình poll cùng lúc = 51 lời gọi Zabbix API."""
    assert run("noc_burst")["zabbix_calls"] <= 6


def _events(r):
    return [tuple(e) for e in r["events"]]


def test_lost_resolved_does_not_silence_device_forever():
    """Trước khi sửa: mất 1 tin RESOLVED -> mọi lần olt-vg01 down sau đó bị lọc
    'duplicate', không kênh nào gửi, phiếu cũ OPEN mãi mãi."""
    r = run("lost_recovery")
    ch = ["email", "sms", "telegram"]
    assert [e[:3] for e in r["events"]] == [["500", "PROBLEM", None], ["501", "PROBLEM", None],
                                             ["501", "RESOLVED", None], ["502", "PROBLEM", None]]
    assert all(e[3] == ch for e in r["events"])
    assert r["tickets"] == [["500", "STALE"], ["501", "CLOSED"], ["502", "OPEN"]]


def test_real_duplicate_still_suppressed():
    r = run("true_duplicate")
    assert [e[:3] for e in r["events"]] == [["600", "PROBLEM", None], ["601", "PROBLEM", "duplicate"]]


def test_zabbix_unreachable_fails_open():
    r = run("zabbix_unreachable")
    assert [e[2] for e in r["events"]] == [None, None]
    assert r["tickets"] == [["700", "OPEN"], ["701", "OPEN"]]
