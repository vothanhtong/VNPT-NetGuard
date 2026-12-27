"""Email người nhận + quy trình xử lý: SỰ CỐ → ĐANG KHẮC PHỤC → ĐÃ KHẮC PHỤC."""

import httpx
import pytest

from app import auth, formatter, main
from app.channels import email
from app.models import ZabbixAlert
from app.store import Store

pytestmark = pytest.mark.anyio


class FakeNoc:
    def __init__(self, fail: bool = False):
        self.calls: list[tuple[str, str, str]] = []
        self.fail = fail

    async def acknowledge(self, eventid, message):
        self.calls.append(("ack", eventid, message))
        return {"eventids": [eventid]}

    async def close(self, eventid, message):
        if self.fail:
            raise RuntimeError("Cannot close problem: trigger does not allow manual closing.")
        self.calls.append(("close", eventid, message))
        return {"eventids": [eventid]}


def _alert(**kw) -> ZabbixAlert:
    return ZabbixAlert(**{"event_id": "77", "status": "PROBLEM", "severity": 5, "host": "olt-vg01",
                          "trigger": "Thiết bị olt-vg01 mất kết nối", **kw})


@pytest.fixture
def svc(tmp_path, monkeypatch):
    store = Store(str(tmp_path / "t.db"))
    s = main.Services(store, None, FakeNoc(), set())
    main.app.state.svc = s
    sent = []

    async def fake_send(subject, body, extra=()):
        sent.append((subject, body, email.recipients(extra)))
        return "ok", "test"

    monkeypatch.setattr(main.email_channel, "send", fake_send)
    s.sent = sent
    for email_, name, role in (("ql@lab.local", "Quản Lý", "manager"), ("a@lab.local", "Nguyễn Văn A", "staff"),
                               ("b@lab.local", "Trần B", "staff")):
        s.accounts.create(email_, name, role, "mat-khau-thu")
    return s


def _client(as_: str | None = "ql@lab.local"):
    ck = {}
    if as_:
        ck[auth.COOKIE] = main.app.state.svc.accounts.login(as_, "mat-khau-thu", "test")[1]
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://localhost", cookies=ck)


# ---------- người nhận ----------
async def test_add_list_delete_recipient(svc):
    async with _client() as c:
        r = await c.post("/api/recipients", json={"name": "Kỹ thuật A", "email": "a@vnpt.vn"})
        assert r.status_code == 200
        rid = r.json()["id"]
        assert (await c.post("/api/recipients", json={"name": "B", "email": "A@VNPT.VN"})).status_code == 409
        assert (await c.post("/api/recipients", json={"name": "C", "email": "khong-phai-email"})).status_code == 422
        assert (await c.post("/api/recipients", json={"name": " ", "email": "c@vnpt.vn"})).status_code == 422
        users = (await c.get("/api/recipients")).json()["users"]
        assert [u["email"] for u in users] == ["a@vnpt.vn"]
        assert (await c.delete(f"/api/recipients/{rid}")).status_code == 200
        assert (await c.delete(f"/api/recipients/{rid}")).status_code == 404
    assert svc.store.recipient_emails() == []


def test_email_recipients_merge_env_and_dashboard(monkeypatch):
    monkeypatch.setattr(email.settings, "smtp_to", ["noc@lab.local"])
    assert email.recipients(("a@vnpt.vn", "NOC@lab.local", "a@vnpt.vn")) == ["noc@lab.local", "a@vnpt.vn"]


async def test_alert_email_goes_to_dashboard_recipients(tmp_path, monkeypatch):
    from app.config import routing
    from app.pipeline import Pipeline

    store = Store(str(tmp_path / "p.db"))
    store.add_recipient("Kỹ thuật A", "a@vnpt.vn")
    got = []

    async def fake_deliver(_http, o):
        got.append(o.recipients)
        return "ok", ""

    monkeypatch.setitem(__import__("app.channels", fromlist=["CHANNELS"]).CHANNELS, "email", fake_deliver)
    p = Pipeline(store, routing, httpx.AsyncClient())
    await p.deliver(1, _alert(), "CRITICAL", 1, ["email"])
    assert got == [("a@vnpt.vn",)]


# ---------- đang khắc phục / đã khắc phục ----------
async def test_ack_records_name_and_emails_in_progress(svc):
    a = _alert()
    tid = svc.store.open_ticket(a, "CRITICAL")
    svc.store.add_recipient("Kỹ thuật A", "a@vnpt.vn")
    async with _client("a@lab.local") as c:
        # "by" do trình duyệt gửi bị bỏ qua: tên luôn lấy từ tài khoản
        r = await c.post("/api/ack", json={"eventid": "77", "by": "Kẻ mạo danh", "message": "đi kiểm tra OLT"})
    assert r.status_code == 200
    assert svc.noc.calls == [("ack", "77", "Đang khắc phục – Nguyễn Văn A: đi kiểm tra OLT")]
    assert svc.store.get_ticket("77")["ack_by"] == "Nguyễn Văn A"
    (subject, body, to), = svc.sent
    assert "ĐANG KHẮC PHỤC" in subject and "olt-vg01" in subject
    assert "Người xử lý: Nguyễn Văn A" in body and f"#{tid}" in body
    assert "a@vnpt.vn" in to


async def test_second_ack_is_rejected_and_sends_no_second_email(svc):
    svc.store.open_ticket(_alert(), "CRITICAL")
    async with _client("a@lab.local") as a, _client("b@lab.local") as b:
        assert (await a.post("/api/ack", json={"eventid": "77"})).status_code == 200
        r = await b.post("/api/ack", json={"eventid": "77"})
        assert r.status_code == 409 and "Nguyễn Văn A" in r.json()["detail"]
        assert (await a.post("/api/ack", json={"eventid": "77"})).status_code == 409
    assert len(svc.sent) == 1 and len(svc.noc.calls) == 1
    assert svc.store.get_ticket("77")["ack_by"] == "Nguyễn Văn A"


async def test_ack_released_when_zabbix_refuses(svc, monkeypatch):
    svc.store.open_ticket(_alert(), "CRITICAL")

    async def down(*_):
        raise RuntimeError("zabbix down")
    monkeypatch.setattr(svc.noc, "acknowledge", down)
    async with _client("a@lab.local") as c:
        assert (await c.post("/api/ack", json={"eventid": "77"})).status_code == 502
    assert svc.store.get_ticket("77")["ack_by"] is None and svc.sent == []


async def test_resolve_without_ticket_or_already_closed(svc):
    async with _client() as c:
        assert (await c.post("/api/resolve", json={"eventid": "999"})).status_code == 404
        svc.store.open_ticket(_alert(), "CRITICAL")
        svc.store.set_ack("77", "A")
        svc.store.close_ticket("77")
        assert (await c.post("/api/resolve", json={"eventid": "77"})).status_code == 409
    assert svc.noc.calls == []


async def test_resolve_requires_in_progress_first(svc):
    svc.store.open_ticket(_alert(), "CRITICAL")
    async with _client() as c:
        r = await c.post("/api/resolve", json={"eventid": "77", "by": "A"})
    assert r.status_code == 409 and svc.noc.calls == []


async def test_resolve_closes_in_zabbix_and_records_name(svc):
    svc.store.open_ticket(_alert(), "CRITICAL")
    svc.store.set_ack("77", "A")
    async with _client("b@lab.local") as c:
        r = await c.post("/api/resolve", json={"eventid": "77", "message": "thay module quang"})
    assert r.status_code == 200
    assert svc.noc.calls == [("close", "77", "Đã khắc phục – Trần B: thay module quang")]
    assert svc.store.get_ticket("77")["resolved_by"] == "Trần B"


async def test_resolve_failure_rolls_back_name(svc):
    svc.noc.fail = True
    svc.store.open_ticket(_alert(), "CRITICAL")
    svc.store.set_ack("77", "A")
    async with _client() as c:
        r = await c.post("/api/resolve", json={"eventid": "77", "by": "Trần B"})
    assert r.status_code == 502 and "manual closing" in r.json()["detail"]
    assert svc.store.get_ticket("77")["resolved_by"] is None


def test_resolved_email_names_who_fixed_it():
    a = _alert(status="RESOLVED", recovery_time="2026.12.16 09:25:58", duration="2m")
    _, body = formatter.email(a, "CRITICAL", 5, False, resolved_by="Trần B")
    assert "Người sửa  : Trần B" in body
    _, body = formatter.email(a, "CRITICAL", 5, False)
    assert "Người sửa" not in body


def test_old_database_gets_new_ticket_columns(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE, host TEXT, "
                "trigger TEXT, level TEXT, status TEXT DEFAULT 'OPEN', notified INTEGER DEFAULT 0, "
                "opened_at REAL, closed_at REAL)")
    con.execute("INSERT INTO tickets(event_id, host) VALUES('1','x')")
    con.commit(); con.close()
    s = Store(str(db))
    s.set_ack("1", "A")
    assert s.get_ticket("1")["ack_by"] == "A"
