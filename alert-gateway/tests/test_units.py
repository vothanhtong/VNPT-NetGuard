"""Unit test cho các phần thêm mới khi refactor (retry, inbox, cache NOC, validate cấu hình)."""

import asyncio
import json
import time

import httpx
import pytest
from pydantic import ValidationError

from app.channels import _http
from app.config import Routing
from app.models import ZabbixAlert
from app.noc import NocService, ZabbixClient
from app.store import Store

pytestmark = pytest.mark.anyio


# ---------- routing.yaml ----------
def test_routing_rejects_unknown_channel():
    with pytest.raises(ValidationError, match="telegarm"):
        Routing.model_validate({"levels": {5: "CRITICAL"}, "channels": {"CRITICAL": ["telegarm"]}})


def test_routing_defaults_and_level_lookup():
    r = Routing.model_validate({"levels": {5: "CRITICAL"}, "channels": {"CRITICAL": ["sms"]}})
    assert r.level_of(5) == "CRITICAL" and r.level_of(9) == "INFO"
    assert r.correlation.storm_threshold == 10


# ---------- retry khi gửi ----------
def _client(responses: list) -> tuple[httpx.AsyncClient, list]:
    calls = []

    def handler(req):
        calls.append(req)
        r = responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), calls


async def test_retry_transient_then_success(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    c, calls = _client([httpx.ConnectError("down"), httpx.Response(503), httpx.Response(200)])
    async with c:
        r = await _http.post(c, "http://x/")
    assert r.status_code == 200 and len(calls) == 3


async def test_no_retry_on_client_error(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    c, calls = _client([httpx.Response(400), httpx.Response(200)])
    async with c:
        r = await _http.post(c, "http://x/")
    assert r.status_code == 400 and len(calls) == 1


async def test_retry_gives_up_and_honours_retry_after(monkeypatch):
    waits = []

    async def fake_sleep(s):
        waits.append(s)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    tg_429 = httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 2}})
    c, calls = _client([tg_429, tg_429, tg_429])
    async with c:
        r = await _http.post(c, "http://x/")
    assert r.status_code == 429 and len(calls) == 3 and waits == [2.0, 2.0]


async def _no_sleep(_):
    return None


# ---------- store ----------
def _alert(**kw) -> ZabbixAlert:
    return ZabbixAlert.model_validate({"event_id": "1", "status": "PROBLEM", "host": "h", "trigger": "t", **kw})


def test_open_ticket_duration_is_never_negative(tmp_path):
    s = Store(str(tmp_path / "db"))
    s.open_ticket(_alert(), "MAJOR")
    assert s.list_tickets()[0]["duration_s"] >= 0  # code cũ: -1 ngay sau khi mở


def test_inbox_roundtrip(tmp_path):
    s = Store(str(tmp_path / "db"))
    a, b = s.inbox_add({"x": 1}, 10.0), s.inbox_add({"x": 2}, 11.0)
    s.inbox_done(a)
    assert [(r["id"], r["payload"]) for r in s.inbox_pending()] == [(b, {"x": 2})]
    s.inbox_prune(time.time() + 1)
    assert s._one("SELECT COUNT(*) n FROM inbox")["n"] == 1  # chỉ xoá bản đã xong


async def test_unfinished_webhooks_are_replayed_on_startup(tmp_path):
    from app.main import Services

    s = Store(str(tmp_path / "db"))
    payload = _alert(event_id="77").model_dump()
    pending = s.inbox_add(payload, 123.0)
    s.inbox_done(s.inbox_add(payload, 124.0))  # đã xong: không phát lại

    seen = []

    class FakePipeline:
        async def process(self, a, received_at):
            seen.append((a.event_id, received_at))

    svc = Services(s, FakePipeline(), None, set())
    assert svc.replay_inbox() == 1
    await asyncio.gather(*svc.tasks)
    assert seen == [("77", 123.0)]
    assert s.inbox_pending() == []
    assert s._one("SELECT done_at FROM inbox WHERE id=?", (pending,))["done_at"] is not None


async def test_handle_marks_done_even_if_processing_crashes(tmp_path):
    from app.main import Services

    s = Store(str(tmp_path / "db"))
    inbox_id = s.inbox_add({}, 1.0)

    class Boom:
        async def process(self, a, received_at):
            raise RuntimeError("bug")

    await Services(s, Boom(), None, set()).handle(inbox_id, _alert(), 1.0)
    assert s.inbox_pending() == []  # không phát lại mãi một bản tin gây lỗi


# ---------- Zabbix client & cache NOC ----------
def _zabbix(fail_auth_once: bool = False):
    log = []
    state = {"fail": fail_auth_once}

    async def handler(req):
        body = json.loads(req.content)
        log.append(body["method"])
        await asyncio.sleep(0.01)
        if body["method"] == "user.login":
            return httpx.Response(200, json={"result": f"tok{log.count('user.login')}"})
        if state["fail"]:
            state["fail"] = False
            return httpx.Response(200, json={"error": {"data": "Session terminated, re-login, please."}})
        return httpx.Response(200, json={"result": body["method"]})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), log


async def test_concurrent_calls_login_once():
    http, log = _zabbix()
    async with http:
        z = ZabbixClient(http, "http://z/", "u", "p")
        await asyncio.gather(*(z.call("host.get", {}) for _ in range(10)))
    assert log.count("user.login") == 1  # code cũ: mỗi request đồng thời tự đăng nhập


async def test_relogin_when_session_expires():
    http, log = _zabbix(fail_auth_once=True)
    async with http:
        z = ZabbixClient(http, "http://z/", "u", "p")
        assert await z.call("host.get", {}) == "host.get"
    assert log == ["user.login", "host.get", "user.login", "host.get"]


async def test_noc_cache_single_flight_errors_and_invalidate(monkeypatch):
    from app import noc

    calls = []

    async def fake_snapshot(_zbx):
        calls.append(1)
        await asyncio.sleep(0.01)
        if len(calls) == 2:
            raise RuntimeError("zabbix down")
        return {"hosts": [], "problems": []}

    monkeypatch.setattr(noc, "snapshot", fake_snapshot)
    svc = NocService(zbx=None, ttl=60)

    await asyncio.gather(*(svc.snapshot() for _ in range(10)))
    assert len(calls) == 1                       # 10 màn hình -> 1 lần lấy

    svc.invalidate()
    for _ in range(3):                           # lỗi cũng được nhớ trong TTL
        with pytest.raises(RuntimeError):
            await svc.snapshot()
    assert len(calls) == 2

    svc.invalidate()
    assert await svc.snapshot() == {"hosts": [], "problems": []}


# ---------- phiếu mồ côi (RESOLVED không tới gateway) ----------
def _pipeline(tmp_path, active_problems):
    from app.pipeline import Pipeline

    routing = Routing.model_validate({"levels": {5: "CRITICAL"}, "channels": {}})  # không kênh: không gọi mạng
    store = Store(str(tmp_path / "db"))
    return Pipeline(store, routing, http=None, active_problems=active_problems), store


def _down(event_id: str) -> ZabbixAlert:
    return _alert(event_id=event_id, severity=5, host="olt-vg01", trigger="Thiết bị olt-vg01 mất kết nối")


def _suppressed(store) -> list:
    return [(e["event_id"], e["suppressed"]) for e in reversed(store.list_events())]


async def test_zabbix_hanging_does_not_hold_alert(tmp_path, monkeypatch):
    from app import pipeline as pl

    monkeypatch.setattr(pl, "VERIFY_TIMEOUT_S", 0.05)

    async def hang(_ids):
        await asyncio.sleep(30)

    p, store = _pipeline(tmp_path, hang)
    await p.process(_down("1"), 1.0)
    t0 = time.perf_counter()
    await p.process(_down("2"), 2.0)
    assert time.perf_counter() - t0 < 1                     # không chờ Zabbix treo
    assert _suppressed(store) == [("1", None), ("2", None)]  # gửi cho chắc
    assert [t["status"] for t in store.list_tickets()] == ["OPEN", "OPEN"]  # không đóng phiếu khi chưa rõ


async def test_zabbix_retry_during_verification_is_not_sent_twice(tmp_path, caplog):
    """Trong lúc chờ Zabbix xác minh, Zabbix gửi lại chính event mới (cùng event_id)."""
    async def slow_none_active(_ids):
        await asyncio.sleep(0.05)
        return set()

    p, store = _pipeline(tmp_path, slow_none_active)
    await p.process(_down("1"), 1.0)                         # phiếu 1 sẽ thành mồ côi
    await asyncio.gather(p.process(_down("2"), 2.0), p.process(_down("2"), 2.1))
    assert sorted(_suppressed(store)[1:], key=lambda e: (e[0], e[1] or "")) == [("2", None), ("2", "retry")]
    assert {t["event_id"]: t["status"] for t in store.list_tickets()} == {"1": "STALE", "2": "OPEN"}
    assert sum("phiếu mồ côi" in r.getMessage() for r in caplog.records) == 1


async def test_orphans_do_not_distort_mttr(tmp_path):
    async def none_active(_ids):
        return set()

    p, store = _pipeline(tmp_path, none_active)
    await p.process(_down("1"), 1.0)
    await p.process(_down("2"), 2.0)
    assert store.stats()["mttr_s"] is None and store.stats()["open_tickets"] == 1


async def test_without_zabbix_check_behaviour_is_unchanged(tmp_path):
    p, store = _pipeline(tmp_path, None)
    await p.process(_down("1"), 1.0)
    await p.process(_down("2"), 2.0)
    assert _suppressed(store) == [("1", None), ("2", "duplicate")]
