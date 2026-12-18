"""Nút "Tạo sự cố demo" (app/demo.py): lệnh gửi tới thiết bị và yêu cầu Zabbix kiểm tra ngay."""
import asyncio

import httpx
import pytest

from app.demo import Demo, DemoError, LINK_BY_ID
from app.topology import DEVICE_BY_HOST


class FakeNoc:
    def __init__(self, down: set[str] = frozenset()):
        self.checked: list = []
        self.down = down

    async def check_now(self, pairs):
        self.checked.append(pairs)
        return len(pairs)

    async def snapshot(self):
        return {"links": [{"id": i, "status": "down" if i in self.down else "up"} for i in LINK_BY_ID]}


def make(token="t0k", status=200):
    sent = []

    def handler(req: httpx.Request):
        sent.append((str(req.url), req.content.decode()))
        return httpx.Response(status, text="ok" if status == 200 else "bad token")

    noc = FakeNoc()
    return Demo(httpx.AsyncClient(transport=httpx.MockTransport(handler)), noc, token), noc, sent


def run(coro):
    async def wrapped():
        r = await coro
        await asyncio.sleep(0)   # cho task "kiểm tra lại" chạy tới chỗ ngủ
        return r
    return asyncio.run(wrapped())


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr("app.demo.SNMP_CACHE_S", 0)


def test_break_sends_down_to_side_a_and_checks_now():
    demo, noc, sent = make()
    ln = next(iter(LINK_BY_ID.values()))
    r = run(demo.break_link(ln["id"]))
    assert r["host"] == ln["a"] and r["if"] == ln["a_if"]
    url, body = sent[0]
    assert url == f"http://{DEVICE_BY_HOST[ln['a']]['ip']}:8088/cgi-bin/ctl"
    assert body == f"token=t0k&action=down&if={ln['a_if']}"
    assert noc.checked[0] == [(ln["a"], f"netguard.if.status[{ln['a_if']}]")]


def test_random_skips_links_already_down():
    demo, noc, _ = make()
    noc.down = set(LINK_BY_ID) - {"core-nt"}
    assert run(demo.break_link("random"))["id"] == "core-nt"


def test_unknown_link_and_device_refusal_raise():
    demo, _, sent = make()
    with pytest.raises(DemoError):
        run(demo.break_link("khong-co"))
    assert sent == []
    demo, _, _ = make(status=403)
    with pytest.raises(DemoError, match="từ chối"):
        run(demo.break_link("core-nt"))


def test_restore_for_ticket_matches_only_demo_port():
    demo, _, sent = make()
    ln = LINK_BY_ID["core-nt"]
    hit = run(demo.restore_for_ticket({"host": ln["a"], "trigger": f"Interface {ln['a_if']} trên {ln['a']} bị DOWN"}))
    assert hit is ln and sent[-1][1].endswith(f"action=up&if={ln['a_if']}")
    assert run(demo.restore_for_ticket({"host": ln["a"], "trigger": "CPU quá tải"})) is None


def test_disabled_without_token():
    demo, _, _ = make(token="")
    assert not demo.enabled
    assert run(demo.restore_for_ticket({"host": "core-nt01", "trigger": "Interface eth1 trên core-nt01 bị DOWN"})) is None
