"""Đăng nhập, phân quyền, chống CSRF, kiểm tra webhook và nâng cấp DB."""
import sqlite3

import httpx
import pytest

from app import auth, main, migrate
from app.models import ZabbixAlert
from app.store import Store
from tests.test_workflow import FakeNoc, _alert

pytestmark = pytest.mark.anyio
PW = "mat-khau-thu"


@pytest.fixture
def svc(tmp_path, monkeypatch):
    s = main.Services(Store(str(tmp_path / "a.db")), None, FakeNoc(), set())
    main.app.state.svc = s
    s.accounts.create("ql@lab.local", "Quản Lý", "manager", PW)
    s.accounts.create("nv@lab.local", "Nhân Viên", "staff", PW)
    return s


def client(**kw):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://localhost", **kw)


async def login(c, email, pw=PW):
    return await c.post("/api/login", json={"email": email, "password": pw})


async def test_login_cookie_and_logout(svc):
    async with client() as c:
        assert (await c.get("/api/me")).json() == {"user": None}
        assert (await login(c, "ql@lab.local", "sai-mat-khau")).status_code == 401
        assert (await login(c, "khong-co@lab.local")).status_code == 401
        r = await login(c, "QL@lab.local")
        cookie = r.headers["set-cookie"].lower()
        assert r.status_code == 200 and "httponly" in cookie and "samesite=strict" in cookie
        assert "password" not in r.text
        assert (await c.get("/api/me")).json()["user"]["name"] == "Quản Lý"
        old = dict(c.cookies)
        await c.post("/api/logout")
    async with client(cookies=old) as c:      # token cũ không dùng lại được
        assert (await c.get("/api/me")).json()["user"] is None


def test_password_and_token_are_not_stored_in_clear(svc):
    _, token = svc.accounts.login("ql@lab.local", PW, "x")
    dump = "\n".join(svc.store.conn.iterdump())
    assert PW not in dump and token not in dump


def test_production_hash_strength(monkeypatch):
    monkeypatch.undo()
    h = auth.hash_password(PW)
    assert h.startswith("scrypt$32768$8$3$") and auth.verify_password(PW, h) and not auth.verify_password("x", h)


async def test_login_rate_limit_per_account(svc):
    async with client() as c:
        for _ in range(auth.MAX_FAILS_EMAIL):
            assert (await login(c, "nv@lab.local", "sai-mat-khau")).status_code == 401
        r = await login(c, "nv@lab.local")          # đúng mật khẩu cũng phải chờ
        assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
        assert (await login(c, "ql@lab.local")).status_code == 200      # tài khoản khác không bị ảnh hưởng
        svc.store._exec("UPDATE login_failures SET at=at-?", (auth.FAIL_WINDOW_S + 1,))
        assert (await login(c, "nv@lab.local")).status_code == 200


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/api/ack", {"eventid": "1"}), ("POST", "/api/resolve", {"eventid": "1"}),
    ("POST", "/api/demo/break", {}), ("POST", "/api/demo/restore", {}),
    ("GET", "/api/recipients", None), ("POST", "/api/recipients", {"name": "a", "email": "a@b.vn"}),
    ("DELETE", "/api/recipients/1", None), ("GET", "/api/users", None),
    ("POST", "/api/users", {"email": "x@lab.local", "name": "x", "password": PW}), ("PATCH", "/api/users/1", {}),
])
async def test_actions_need_login_and_role(svc, method, path, body):
    async with client() as c:
        assert (await c.request(method, path, json=body)).status_code == 401
        await login(c, "nv@lab.local")
        code = (await c.request(method, path, json=body)).status_code
        assert (code != 401 and code != 403) if path in ("/api/ack", "/api/resolve") else code == 403


async def test_public_views_hide_recipient_addresses(svc):
    svc.store.add_recipient("Kỹ thuật A", "bimat@vnpt.vn")
    row = svc.store.add_event(_alert(), "CRITICAL", 1.0, False, None, None)
    svc.store.add_delivery(row, "email", "ok", "to=bimat@vnpt.vn")
    svc.store.add_delivery(row, "sms", "ok", "to=+84900000001")

    class Noc(FakeNoc):
        async def snapshot(self):
            return {"problems": []}
    svc.noc = Noc()
    paths = ("/api/noc", "/api/events", "/api/tickets", "/api/stats", "/alerts", "/api/me")
    async with client() as c:
        for p in paths:
            t = (await c.get(p)).text
            assert "bimat" not in t and "849000" not in t and "@lab.local" not in t, p
        await login(c, "nv@lab.local")
        for p in paths[:-1]:
            assert "bimat" not in (await c.get(p)).text, p
        await login(c, "ql@lab.local")
        assert "bimat" in (await c.get("/api/noc")).text


async def test_locking_account_kills_sessions_immediately(svc):
    nv = svc.accounts.by_email("nv@lab.local")
    async with client() as ql, client() as c:
        await login(ql, "ql@lab.local")
        await login(c, "nv@lab.local")
        assert (await c.get("/api/me")).json()["user"]
        assert (await ql.patch(f"/api/users/{nv['id']}", json={"active": False})).status_code == 200
        assert (await c.get("/api/me")).json()["user"] is None
        assert (await login(c, "nv@lab.local")).status_code == 401
        # mở khoá lại không làm phiên cũ sống lại
        await ql.patch(f"/api/users/{nv['id']}", json={"active": True})
        assert (await c.get("/api/me")).json()["user"] is None


async def test_last_manager_is_protected(svc):
    ql = svc.accounts.by_email("ql@lab.local")
    async with client() as c:
        await login(c, "ql@lab.local")
        assert (await c.patch(f"/api/users/{ql['id']}", json={"active": False})).status_code == 409
    with pytest.raises(auth.AccountError):
        svc.accounts.update(ql["id"], role="staff")


async def test_change_password_revokes_other_sessions(svc):
    async with client() as a, client() as b:
        await login(a, "nv@lab.local")
        await login(b, "nv@lab.local")
        assert (await a.post("/api/me/password", json={"current": "sai", "new": "mat-khau-moi"})).status_code == 403
        assert (await a.post("/api/me/password", json={"current": PW, "new": "ngan"})).status_code == 422
        assert (await a.post("/api/me/password", json={"current": PW, "new": "mat-khau-moi"})).status_code == 200
        assert (await a.get("/api/me")).json()["user"] and not (await b.get("/api/me")).json()["user"]


# ---------- CSRF ----------
@pytest.mark.parametrize("headers,code", [
    ({"Origin": "http://evil.example"}, 403), ({"Origin": "null"}, 403),
    ({"Origin": "http://localhost:8025"}, 403), ({"Sec-Fetch-Site": "cross-site"}, 403),
    ({"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"}, 200), ({}, 200),
])
async def test_cross_site_writes_are_rejected(svc, headers, code):
    svc.store.open_ticket(_alert(), "CRITICAL")
    async with client() as c:
        await login(c, "nv@lab.local")
        # Không Content-Type: cách trang lạ gửi JSON mà không bị trình duyệt hỏi CORS trước
        r = await c.post("/api/ack", content=b'{"eventid":"77"}', headers=headers)
    assert r.status_code == code
    assert bool(svc.store.get_ticket("77")["ack_by"]) == (code == 200)


async def test_oversized_body_rejected(svc):
    async with client() as c:
        assert (await c.post("/api/login", content=b"x" * 300_000)).status_code == 413


# ---------- webhook ----------
GOOD = {"event_id": "5", "status": "PROBLEM", "severity": "5", "host": "olt-vg01", "trigger": "x"}


async def test_webhook_requires_configured_token(svc, monkeypatch):
    async with client() as c:
        for token in ("", main.EXAMPLE_TOKEN):
            monkeypatch.setattr(main.settings, "gateway_token", token)
            r = await c.post("/webhook/zabbix", json=GOOD, headers={"X-NetGuard-Token": token})
            assert r.status_code == 503
        monkeypatch.setattr(main.settings, "gateway_token", "bi-mat")
        assert (await c.post("/webhook/zabbix", json=GOOD)).status_code == 401


@pytest.mark.parametrize("bad", [{"host": " "}, {"trigger": ""}, {"event_id": ""}, {"event_id": "a b"},
                                 {"status": "abc"}, {"severity": 99}, {"severity": -1}])
async def test_webhook_rejects_junk(svc, monkeypatch, bad):
    monkeypatch.setattr(main.settings, "gateway_token", "bi-mat")
    async with client() as c:
        r = await c.post("/webhook/zabbix", json={**GOOD, **bad}, headers={"X-NetGuard-Token": "bi-mat"})
    assert r.status_code == 422 and svc.store.inbox_pending() == []


def test_long_text_is_cut_not_rejected():
    a = ZabbixAlert.model_validate({**GOOD, "trigger": "x" * 5000, "message": "y" * 9999})
    assert len(a.trigger) == len(a.message) == 2048


async def test_invalid_inbox_row_does_not_block_startup(svc):
    svc.store.inbox_add({**GOOD, "host": ""}, 1.0)
    assert svc.replay_inbox() == 1 and not svc.tasks
    assert svc.store.inbox_pending() == []


# ---------- migration ----------
def test_migration_backs_up_and_keeps_old_data(tmp_path):
    db = tmp_path / "cu.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE recipients (id INTEGER PRIMARY KEY, name TEXT, email TEXT, created_at REAL)")
    con.execute("INSERT INTO recipients VALUES(1,'A','a@b.vn',1)")
    con.commit()
    con.close()
    s = Store(str(db))
    assert s.recipient_emails() == ["a@b.vn"]
    [bak] = (tmp_path / "backups").glob("cu-*.db")
    assert sqlite3.connect(bak).execute("SELECT email FROM recipients").fetchone() == ("a@b.vn",)
    assert migrate.apply(s.conn) == []              # chạy lại: không làm gì
    Store(str(db))
    assert len(list((tmp_path / "backups").iterdir())) == 1


def test_failed_migration_rolls_back(tmp_path, monkeypatch):
    s = Store(str(tmp_path / "x.db"))
    d = tmp_path / "m"
    d.mkdir()
    (d / "9000_hong.sql").write_text("CREATE TABLE nua_chung (a);\nCREATE TABLE users (a);\n")
    monkeypatch.setattr(migrate, "MIGRATIONS", d)
    with pytest.raises(sqlite3.OperationalError):
        migrate.apply(s.conn)
    assert not s._one("SELECT 1 FROM sqlite_master WHERE name='nua_chung'")
