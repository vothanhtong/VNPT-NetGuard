"""Phiếu xử lý sự cố: luồng trạng thái, quyền xem/sửa, chống trùng, liên kết với Zabbix."""
import asyncio
import time

import httpx
import pytest

from app import auth, main
from app.config import routing
from app.pipeline import Pipeline
from app.store import Store
from tests.test_workflow import FakeNoc, _alert

pytestmark = pytest.mark.anyio
PW = "mat-khau-thu"
RESULT = {"cause": "Đứt cáp quang", "solution": "Hàn lại mối cáp"}


class Env:
    def __init__(self, tmp_path):
        self.store = Store(str(tmp_path / "w.db"))
        self.active: set[str] | Exception = set()

        async def active_problems(ids):
            if isinstance(self.active, Exception):
                raise self.active
            return {i for i in ids if i in self.active}
        svc = main.Services(self.store, None, FakeNoc(), set())
        svc.pipeline = Pipeline(self.store, routing, httpx.AsyncClient(), active_problems, svc.work_orders,
                                svc.mailer)
        self.svc = main.app.state.svc = svc
        self.ids = {k: svc.accounts.create(f"{k}@lab.local", n, r, PW)["id"] for k, n, r in
                    (("ql", "Quản Lý", "manager"), ("a", "Nhân Viên A", "staff"), ("b", "Nhân Viên B", "staff"))}
        self.clients = {}

    def __call__(self, who):
        if who not in self.clients:
            ck = {auth.COOKIE: self.svc.accounts.login(f"{who}@lab.local", PW, "t")[1]} if who else {}
            self.clients[who] = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                                  base_url="http://localhost", cookies=ck)
        return self.clients[who]

    async def post(self, who, path, body=None):
        return await self(who).post("/api/work-orders" + path, json=body or {})

    async def make(self, assignee="a", **kw):
        r = await self.post("ql", "", {"title": "Mất kết nối OLT", "device": "olt-vg01", "priority": "MAJOR",
                                       "assignee_id": self.ids[assignee] if assignee else None, **kw})
        assert r.status_code == 201, r.text
        return r.json()

    async def to(self, status, wid, who="a"):
        """Đưa phiếu mới giao tới trạng thái cần thử."""
        await self(who).get(f"/api/work-orders/{wid}")
        if status in ("IN_PROGRESS", "DONE", "CLOSED"):
            assert (await self.post(who, f"/{wid}/start")).status_code == 200
        if status in ("DONE", "CLOSED"):
            assert (await self.post(who, f"/{wid}/complete", RESULT)).status_code == 200
        if status == "CLOSED":
            assert (await self.post("ql", f"/{wid}/close")).status_code == 200


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


async def test_full_flow_records_history_and_times(env):
    w = await env.make()
    assert w["code"].startswith("SC-") and w["status"] == "ASSIGNED" and "Vạn" in w["location"]
    u = f"/{w['id']}"
    assert (await env("ql").get("/api/work-orders" + u)).json()["status"] == "ASSIGNED"     # quản lý mở: không tính là đã xem
    seen = (await env("a").get("/api/work-orders" + u)).json()
    assert seen["status"] == "SEEN" and seen["seen_at"]
    assert (await env("a").get("/api/work-orders" + u)).json()["seen_at"] == seen["seen_at"]
    r = (await env.post("a", u + "/start")).json()
    assert r["status"] == "IN_PROGRESS" and r["warning"] is None
    assert (await env.post("a", u + "/complete", RESULT)).json()["status"] == "DONE"
    assert (await env.post("ql", u + "/close")).json()["status"] == "CLOSED"
    d = (await env("ql").get("/api/work-orders" + u)).json()
    assert [(h["action"], h["actor_name"]) for h in d["history"]] == [
        ("created", "Quản Lý"), ("assigned", "Quản Lý"), ("seen", "Nhân Viên A"), ("started", "Nhân Viên A"),
        ("completed", "Nhân Viên A"), ("closed", "Quản Lý")]
    assert all(d[k] for k in ("created_at", "assigned_at", "seen_at", "started_at", "done_at", "closed_at"))
    assert d["cause"] == RESULT["cause"] and d["solution"] == RESULT["solution"]


async def test_staff_cannot_see_or_touch_others(env):
    w = await env.make("a")
    u = f"/{w['id']}"
    for path, body in (("/start", {}), ("/complete", RESULT)):
        assert (await env.post("b", u + path, body)).status_code == 404
    r = await env("b").get("/api/work-orders" + u)
    missing = await env("b").get("/api/work-orders/99999")
    assert r.status_code == missing.status_code == 404 and r.text == missing.text
    lst = (await env("b").get("/api/work-orders", params={"assignee_id": env.ids["a"]})).json()
    assert lst["items"] == [] and lst["total"] == 0 and sum(lst["counts"].values()) == 0
    assert (await env("a").get("/api/work-orders")).json()["total"] == 1
    assert env.store._one("SELECT status FROM work_orders")["status"] == "ASSIGNED"


async def test_staff_cannot_do_manager_actions_and_anonymous_nothing(env):
    w = await env.make("a")
    u = f"/{w['id']}"
    for path, body in (("", {"title": "x", "device": "y"}), (u + "/assign", {"assignee_id": env.ids["a"]}),
                       (u + "/close", {}), (u + "/reopen", {"reason": "x"})):
        assert (await env.post("a", path, body)).status_code == 403, path
        assert (await env.post(None, path, body)).status_code == 401, path
    assert (await env("a").get("/api/work-orders/options")).status_code == 403
    for p in ("", u, "/options"):
        assert (await env(None).get("/api/work-orders" + p)).status_code == 401
    for path in ("/start", "/complete"):     # quản lý không làm thay nhân viên
        assert (await env.post("ql", u + path, RESULT)).status_code == 403


ACTIONS = {"start": ("a", {}), "complete": ("a", RESULT), "close": ("ql", {}), "reopen": ("ql", {"reason": "chưa đạt"})}
ALLOWED = {"ASSIGNED": set(), "SEEN": {"start"}, "IN_PROGRESS": {"complete"}, "DONE": {"close", "reopen"}, "CLOSED": set()}


@pytest.mark.parametrize("status", list(ALLOWED))
@pytest.mark.parametrize("action", list(ACTIONS))
async def test_no_status_skipping(env, status, action):
    w = await env.make()
    if status != "ASSIGNED":
        await env.to(status, w["id"])
    who, body = ACTIONS[action]
    r = await env.post(who, f"/{w['id']}/{action}", body)
    assert r.status_code == (200 if action in ALLOWED[status] else 409), r.text
    if r.status_code == 409:
        assert env.store._one("SELECT status FROM work_orders")["status"] == status


@pytest.mark.parametrize("body", [{}, {"cause": "x"}, {"solution": "x"}, {"cause": "  ", "solution": "\n"}])
async def test_complete_requires_cause_and_solution(env, body):
    w = await env.make()
    await env.to("IN_PROGRESS", w["id"])
    r = await env.post("a", f"/{w['id']}/complete", body)
    assert r.status_code == 422 and "nguyên nhân" in r.json()["detail"]
    assert env.store._one("SELECT status FROM work_orders")["status"] == "IN_PROGRESS"


async def test_reopen_needs_reason_and_goes_back_to_in_progress(env):
    w = await env.make()
    await env.to("DONE", w["id"])
    assert (await env.post("ql", f"/{w['id']}/reopen", {"reason": " "})).status_code == 422
    r = (await env.post("ql", f"/{w['id']}/reopen", {"reason": "Vẫn chập chờn"})).json()
    assert r["status"] == "IN_PROGRESS" and r["done_at"] is None and r["cause"]
    assert (await env.post("a", f"/{w['id']}/complete", RESULT)).status_code == 200


async def test_total_time_excludes_waiting_for_review(env):
    w = await env.make()
    await env.to("IN_PROGRESS", w["id"])
    env.store._exec("UPDATE work_orders SET work_since=work_since-100")
    assert (await env.post("a", f"/{w['id']}/complete", RESULT)).json()["total_seconds"] == 100
    await env.post("ql", f"/{w['id']}/reopen", {"reason": "x"})
    env.store._exec("UPDATE work_orders SET work_since=work_since-50")
    assert (await env.post("a", f"/{w['id']}/complete", RESULT)).json()["total_seconds"] == 150


async def test_reassign_moves_access(env):
    w = await env.make("a")
    await env.to("IN_PROGRESS", w["id"])
    assert (await env.post("ql", f"/{w['id']}/assign", {"assignee_id": env.ids["a"]})).status_code == 409
    r = (await env.post("ql", f"/{w['id']}/assign", {"assignee_id": env.ids["b"], "note": "A nghỉ phép"})).json()
    assert r["status"] == "ASSIGNED" and r["seen_at"] is None and r["started_at"] is None
    assert (await env("a").get(f"/api/work-orders/{w['id']}")).status_code == 404
    assert (await env.post("a", f"/{w['id']}/complete", RESULT)).status_code == 404
    assert (await env("b").get(f"/api/work-orders/{w['id']}")).json()["status"] == "SEEN"


async def test_assignee_must_be_active_staff(env):
    w = await env.make(None)
    assert w["status"] == "NEW"
    env.svc.accounts.update(env.ids["b"], active=False)
    for uid in (env.ids["ql"], env.ids["b"], 9999):
        assert (await env.post("ql", f"/{w['id']}/assign", {"assignee_id": uid})).status_code == 422


async def test_input_validation(env):
    for bad in ({"title": " "}, {"device": "", "location": ""}, {"priority": "KHAN"}, {"due_at": time.time() - 60},
                {"title": "x" * 301}):
        r = await env.post("ql", "", {"title": "t", "device": "d", **bad})
        assert r.status_code == 422, bad
    assert (await env("ql").get(f"/api/work-orders/{10**30}")).status_code == 422
    assert env.store._one("SELECT COUNT(*) n FROM work_orders")["n"] == 0


async def test_filters_and_counts(env):
    await env.make("a", priority="CRITICAL")
    await env.make("b", priority="MINOR")
    await env.make(None)
    g = lambda **q: env("ql").get("/api/work-orders", params=q)  # noqa: E731
    assert (await g()).json()["counts"] == {"NEW": 1, "ASSIGNED": 2, "SEEN": 0, "IN_PROGRESS": 0, "DONE": 0, "CLOSED": 0}
    assert (await g(status="NEW")).json()["total"] == 1
    assert (await g(priority="CRITICAL")).json()["total"] == 1
    assert (await g(assignee_id=env.ids["b"], status="ASSIGNED")).json()["total"] == 1
    assert (await g(status="' OR 1=1")).status_code == 422


# ---------- tạo từ cảnh báo + Zabbix ----------
async def test_one_open_work_order_per_incident(env):
    env.store.open_ticket(_alert(), "CRITICAL")
    rs = await asyncio.gather(*(env.post("ql", "", {"event_id": "77"}) for _ in range(5)))
    assert sorted(r.status_code for r in rs) == [201, 409, 409, 409, 409]
    w = next(r.json() for r in rs if r.status_code == 201)
    dup = next(r.json()["detail"] for r in rs if r.status_code == 409)
    assert dup["code"] == "duplicate" and dup["id"] == w["id"]
    assert w["device"] == "olt-vg01" and w["priority"] == "CRITICAL" and "mất kết nối" in w["title"]
    assert (await env.post("ql", "", {"event_id": "404"})).status_code == 404


async def test_start_acks_zabbix_and_failure_only_warns(env, monkeypatch):
    env.store.open_ticket(_alert(), "CRITICAL")
    w = await env.make("a", event_id="77")
    await env.to("SEEN", w["id"])

    async def down(*_):
        raise RuntimeError("zabbix down")
    with monkeypatch.context() as m:
        m.setattr(env.svc.noc, "acknowledge", down)
        r = await env.post("a", f"/{w['id']}/start")
    assert r.status_code == 200 and r.json()["status"] == "IN_PROGRESS" and "Zabbix" in r.json()["warning"]
    d = (await env("ql").get(f"/api/work-orders/{w['id']}")).json()
    assert d["history"][-1]["action"] == "zabbix_error"
    assert env.store.get_ticket("77")["ack_by"] is None         # vẫn xác nhận lại được trên dashboard
    # phiếu khác, Zabbix hoạt động
    env.store.open_ticket(_alert(event_id="78", host="agg-nt01"), "CRITICAL")
    w2 = await env.make("a", event_id="78")
    await env.to("IN_PROGRESS", w2["id"])
    assert env.svc.noc.calls[-1][:2] == ("ack", "78") and env.store.get_ticket("78")["ack_by"] == "Nhân Viên A"


async def test_close_warns_when_zabbix_still_failing(env):
    env.store.open_ticket(_alert(), "CRITICAL")
    w = await env.make("a", event_id="77")
    await env.to("DONE", w["id"])                               # vẫn cho hoàn thành
    assert (await env("ql").get(f"/api/work-orders/{w['id']}")).json()["zabbix_active"] is True
    for state in ({"77"}, RuntimeError("zabbix down")):
        env.active = state
        r = await env.post("ql", f"/{w['id']}/close")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "zabbix_active"
    r = await env.post("ql", f"/{w['id']}/close", {"confirm_active": True})
    assert r.json()["status"] == "CLOSED"
    d = (await env("ql").get(f"/api/work-orders/{w['id']}")).json()
    assert "đã được cảnh báo" in d["history"][-1]["note"]


async def test_close_without_warning_when_zabbix_says_ok(env):
    env.store.open_ticket(_alert(), "CRITICAL")
    w = await env.make("a", event_id="77")
    await env.to("DONE", w["id"])
    env.active = set()          # Zabbix đã hết sự cố nhưng tin RESOLVED chưa tới gateway
    assert (await env.post("ql", f"/{w['id']}/close")).status_code == 200


async def test_zabbix_recovery_and_recurrence_update_same_work_order(env, monkeypatch):
    async def no_send(*_, **__):
        return True
    monkeypatch.setattr(env.svc.pipeline, "deliver", no_send)
    p = env.svc.pipeline
    await p.process(_alert(), time.time())
    w = await env.make("a", event_id="77")
    await p.process(_alert(status="RESOLVED"), time.time())
    d = (await env("ql").get(f"/api/work-orders/{w['id']}")).json()
    assert d["zabbix_active"] is False and d["status"] == "ASSIGNED" and d["history"][-1]["action"] == "zabbix_resolved"
    await p.process(_alert(event_id="90"), time.time())
    d = (await env("ql").get(f"/api/work-orders/{w['id']}")).json()
    assert d["zabbix_active"] is True and d["event_id"] == "90" and d["history"][-1]["action"] == "zabbix_problem"
    assert (await env.post("ql", "", {"event_id": "90"})).status_code == 409


async def test_work_order_bug_never_blocks_alert(env, monkeypatch):
    sent = []

    async def deliver(*a, **_):
        sent.append(a[0])
        return True

    def boom(*_):
        raise RuntimeError("lỗi phiếu")
    monkeypatch.setattr(env.svc.pipeline, "deliver", deliver)
    monkeypatch.setattr(env.svc.work_orders, "_zabbix", boom)
    await env.svc.pipeline.process(_alert(), time.time())
    await env.svc.pipeline.process(_alert(status="RESOLVED"), time.time())
    assert len(sent) == 2


async def test_dashboard_actions_respect_assignment(env):
    env.store.open_ticket(_alert(), "CRITICAL")
    await env.make("a", event_id="77")
    assert (await env("b").post("/api/ack", json={"eventid": "77"})).status_code == 403
    assert (await env("a").post("/api/ack", json={"eventid": "77"})).status_code == 200
    assert (await env("b").post("/api/resolve", json={"eventid": "77"})).status_code == 403

    class Noc(FakeNoc):
        async def snapshot(self):
            return {"problems": [{"host": "olt-vg01", "name": _alert().trigger, "eventid": "77"}]}
    env.svc.noc = Noc()
    has = {who: "wo" in (await env(who).get("/api/noc")).json()["problems"][0] for who in ("ql", "a", "b", None)}
    assert has == {"ql": True, "a": True, "b": False, None: False}
