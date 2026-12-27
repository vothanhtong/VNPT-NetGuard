"""Email và chuông của phiếu xử lý; hàng đợi gửi lại; thư cảnh báo không bị mất khi SMTP lỗi."""
import asyncio
import re
import smtplib
import time

import pytest

from app import mailer
from app.channels import CHANNELS, email
from app.mailer import Mailer
from tests.test_workorders import RESULT, Env, _alert

pytestmark = pytest.mark.anyio


class Smtp:
    """SMTP giả ở tầng smtplib, để cả đường gửi thật (header, nhiều người nhận) được chạy."""

    def __init__(self):
        self.box, self.down, self.quit_fails = [], False, False

    def __call__(self, host, port, **_):
        if self.down:
            raise ConnectionRefusedError(61, "Connection refused")
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.quit_fails:
            raise smtplib.SMTPResponseException(421, b"bye")

    def send_message(self, m):
        self.box.append({"to": m["To"], "subject": m["Subject"], "body": m.get_content(), "id": m["Message-ID"]})
        return {}

    def take(self):
        out, self.box = self.box, []
        return out


@pytest.fixture
def smtp(monkeypatch):
    s = Smtp()
    monkeypatch.setattr(smtplib, "SMTP", s)
    monkeypatch.setattr(email.settings, "smtp_host", "mail.test")
    monkeypatch.setattr(email.settings, "app_base_url", "http://noc.local:8000")
    return s


@pytest.fixture
def env(tmp_path, smtp):
    e = Env(tmp_path)

    async def sent():
        await e.svc.mailer.flush()
        return sorted((m["to"].split("@")[0], re.sub(r"\[.*?\]", "", m["subject"]).split(":")[0].strip()) for m in smtp.take())
    e.sent = sent
    return e


async def bell(env, who):
    return (await env(who).get("/api/notifications")).json()


async def test_who_gets_what_at_each_step(env, smtp):
    w = await env.make("a")
    u = f"/{w['id']}"
    assert await env.sent() == [("a", "Giao phiếu"), ("ql", "Đã giao phiếu")]
    await env("a").get("/api/work-orders" + u)
    await env.post("a", u + "/start")
    assert await env.sent() == []                       # đã xem / bắt đầu: không gửi mail
    assert "đã xem phiếu" in (await bell(env, "ql"))["items"][0]["text"]
    await env.post("a", u + "/complete", RESULT)
    assert await env.sent() == [("a", "Đã ghi nhận hoàn thành"), ("ql", "Đã hoàn thành")]
    await env.post("ql", u + "/reopen", {"reason": "Vẫn chập chờn"})
    assert await env.sent() == [("a", "Mở lại phiếu")]
    await env.post("a", u + "/complete", RESULT)
    await env.sent()
    await env.post("ql", u + "/close")
    assert await env.sent() == [("a", "Đã đóng phiếu")]
    assert [i["event"] for i in (await bell(env, "a"))["items"]] == ["closed", "completed", "reopened", "completed", "assigned"]
    assert [i["event"] for i in (await bell(env, "ql"))["items"]] == ["completed", "completed", "seen", "assigned"]
    assert (await bell(env, "b"))["items"] == []


async def test_email_contents(env, smtp):
    w = await env.make("a", title="Mất kết nối\r\nBcc: x@evil.test", description="Kiểm tra tủ ODF", due_at=time.time() + 7200)
    await env.svc.mailer.flush()
    m = next(m for m in smtp.take() if m["to"] == "a@lab.local")
    assert "\n" not in m["subject"] and w["code"] in m["subject"]
    for part in (w["code"], "Mất kết nối", "olt-vg01", "MAJOR", "Nhân Viên A", "Hạn xử lý", "Kiểm tra tủ ODF",
                 f"http://noc.local:8000/phieu?id={w['id']}"):
        assert part in m["body"], part
    await env.to("IN_PROGRESS", w["id"])
    env.store._exec("UPDATE work_orders SET work_since=work_since-3725")
    await env.post("a", f"/{w['id']}/complete", RESULT)
    await env.svc.mailer.flush()
    for m in smtp.take():
        assert RESULT["cause"] in m["body"] and RESULT["solution"] in m["body"] and "1 giờ 2 phút" in m["body"]


async def test_reassign_notifies_old_staff_in_app_only(env):
    w = await env.make("a")
    await env.sent()
    await env.post("ql", f"/{w['id']}/assign", {"assignee_id": env.ids["b"]})
    assert await env.sent() == [("b", "Giao phiếu"), ("ql", "Đổi người xử lý")]
    top = (await bell(env, "a"))["items"][0]
    assert "chuyển cho người khác" in top["text"] and "Nhân Viên B" not in top["text"]


async def test_unsent_mail_to_replaced_or_locked_person_is_cancelled(env):
    w = await env.make("a")                             # thư chưa kịp gửi thì đổi người
    await env.post("ql", f"/{w['id']}/assign", {"assignee_id": env.ids["b"]})
    env.svc.accounts.update(env.ids["b"], active=False)
    assert await env.sent() == [("ql", "Đã giao phiếu"), ("ql", "Đổi người xử lý")]


async def test_locked_manager_falls_back_to_active_managers(env):
    acc = env.svc.accounts
    acc.create("ql2@lab.local", "Quản Lý 2", "manager", "mat-khau-thu")
    acc.create("ql3@lab.local", "Quản Lý 3", "manager", "mat-khau-thu")
    w = await env.make("a")
    await env.to("IN_PROGRESS", w["id"])
    await env.sent()
    acc.update(env.ids["ql"], active=False)
    await env.post("a", f"/{w['id']}/complete", RESULT)
    assert await env.sent() == [("a", "Đã ghi nhận hoàn thành"), ("ql2", "Đã hoàn thành"), ("ql3", "Đã hoàn thành")]


async def test_smtp_down_keeps_work_order_then_retries_without_duplicates(env, smtp):
    smtp.down = True
    w = await env.make("a")
    assert w["status"] == "ASSIGNED"
    await env.svc.mailer.flush()
    d = (await env("ql").get(f"/api/work-orders/{w['id']}")).json()
    assert {(m["status"], m["attempts"]) for m in d["mails"]} == {("pending", 1)}
    assert all("refused" in m["last_error"] for m in d["mails"])
    assert "mails" not in (await env("a").get(f"/api/work-orders/{w['id']}")).json()
    smtp.down = False
    assert await env.sent() == []                       # chưa tới giờ thử lại
    env.store._exec("UPDATE mail_outbox SET next_attempt_at=0")
    await asyncio.gather(env.svc.mailer.flush(), env.svc.mailer.flush(), Mailer(env.store).flush())
    assert len(smtp.take()) == 2                        # nhiều vòng gửi song song vẫn chỉ một thư mỗi người
    assert await env.sent() == []


async def test_give_up_then_manual_retry(env, smtp):
    smtp.down = True
    w = await env.make("a")
    for _ in range(mailer.MAX_ATTEMPTS + 2):
        env.store._exec("UPDATE mail_outbox SET next_attempt_at=0")
        await env.svc.mailer.flush()
    mails = (await env("ql").get("/api/mail", params={"status": "failed"})).json()
    assert len(mails) == 2 and mails[0]["attempts"] == mailer.MAX_ATTEMPTS
    smtp.down = False
    url = f"/api/mail/{mails[0]['id']}/retry"
    assert (await env("a").post(url)).status_code == 403
    assert (await env("ql").post(url)).status_code == 200
    assert len(await env.sent()) == 1
    assert (await env("ql").post(url)).status_code == 409       # đã gửi thì không gửi lần hai
    assert w["id"]


async def test_error_after_server_accepted_is_not_resent(env, smtp):
    smtp.quit_fails = True
    await env.make("a")
    assert len(await env.sent()) == 2
    env.store._exec("UPDATE mail_outbox SET next_attempt_at=0")
    assert await env.sent() == []


async def test_crash_while_sending_is_flagged_not_resent(env):
    await env.make("a")
    env.store._exec("UPDATE mail_outbox SET status='sending'")
    env.svc.mailer.recover()
    assert await env.sent() == []
    assert {m["status"] for m in env.svc.mailer.list()} == {"failed"}


async def test_failed_action_queues_nothing(env):
    w = await env.make("a")
    await env.sent()
    await env.post("a", f"/{w['id']}/complete", RESULT)          # sai thứ tự -> 409
    assert await env.sent() == []


async def test_bell_read_and_isolation(env):
    await env.make("a")
    b = await bell(env, "a")
    assert b["unread"] == 1
    nid = b["items"][0]["id"]
    await env("b").post("/api/notifications/read", json={"id": nid})       # người khác không đánh dấu hộ được
    assert (await bell(env, "a"))["unread"] == 1
    assert (await env("a").post("/api/notifications/read", json={"id": nid})).json()["unread"] == 0
    assert (await env(None).get("/api/notifications")).status_code == 401


async def test_zabbix_recovery_rings_bell_for_both(env):
    p = env.svc.pipeline
    await p.process(_alert(), time.time())
    w = await env.make("a", event_id="77")
    await env.to("DONE", w["id"])
    assert "Zabbix vẫn báo" in (await bell(env, "ql"))["items"][0]["text"]
    await p.process(_alert(status="RESOLVED"), time.time())
    for who in ("a", "ql"):
        assert (await bell(env, who))["items"][0]["event"] == "zabbix_resolved"


# ---------- lỗi 6: thư cảnh báo ----------
async def test_alert_email_is_retried_and_recovery_follows_in_order(env, smtp, monkeypatch):
    async def fail(*_):
        return "failed", "HTTP 500"
    for ch in ("sms", "telegram"):
        monkeypatch.setitem(CHANNELS, ch, fail)          # mọi kênh đều lỗi
    p, m = env.svc.pipeline, env.svc.mailer
    smtp.down = True
    await p.process(_alert(), time.time())
    await p.process(_alert(status="RESOLVED"), time.time())
    assert smtp.take() == []
    smtp.down = False
    for _ in range(2):
        env.store._exec("UPDATE mail_outbox SET next_attempt_at=0")
        await m.flush()
    assert [re.search(r"\] ([^:\[\]]+):", x["subject"])[1] for x in smtp.take()] == ["SỰ CỐ", "ĐÃ KHẮC PHỤC"]
    ev = env.store.list_events()
    assert all(any(d["channel"] == "email" and d["status"] == "ok" for d in e["deliveries"]) for e in ev)


async def test_in_progress_email_is_retried(env, smtp):
    env.store.open_ticket(_alert(), "CRITICAL")
    smtp.down = True
    assert (await env("a").post("/api/ack", json={"eventid": "77"})).status_code == 200
    smtp.down = False
    env.store._exec("UPDATE mail_outbox SET next_attempt_at=0")
    await env.svc.mailer.flush()
    [m] = smtp.take()
    assert "ĐANG KHẮC PHỤC" in m["subject"]
