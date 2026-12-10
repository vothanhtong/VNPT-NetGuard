"""Test cho các bản sửa bảo mật (xem docs/bao-cao-bao-mat.md)."""

import base64
import importlib.util
import logging
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from app.security import Guard, RedactFilter, redact
from tests.test_behaviour import HERE, run

pytestmark = pytest.mark.anyio


# ---------- che bí mật ----------
def test_redact_telegram_token_and_url_credentials():
    url = "POST https://api.telegram.org/bot7012345678:AAH-abc_DEF123/sendMessage ok"
    assert redact(url) == "POST https://api.telegram.org/bot<redacted>/sendMessage ok"
    assert redact("http://sms:p4ss@192.168.1.50:8080/message") == "http://<redacted>@192.168.1.50:8080/message"
    assert redact("to=+84900000001 id=1") == "to=+84900000001 id=1"


def test_log_filter_redacts_formatted_args():
    rec = logging.LogRecord("httpx", logging.INFO, __file__, 1, 'HTTP Request: %s %s "%s"',
                            ("POST", "https://api.telegram.org/bot123:abc/sendMessage", "200 OK"), None)
    RedactFilter().filter(rec)
    assert "123:abc" not in rec.getMessage() and "bot<redacted>" in rec.getMessage()


def test_gateway_logs_never_contain_bot_token():
    """Chạy toàn bộ kịch bản golden (có gửi Telegram) và quét log của gateway."""
    out = subprocess.run([sys.executable, str(HERE / "harness.py"), "golden"],
                         capture_output=True, text=True, timeout=120, cwd=HERE.parent)
    assert out.returncode == 0
    assert "123:abc" not in out.stderr and "123:abc" not in out.stdout


# ---------- Host header + đăng nhập ----------
def _app(password: str = "", hosts=("localhost", "127.0.0.1", "::1", "alert-gateway")):
    ok = lambda _r: PlainTextResponse("ok")  # noqa: E731
    inner = Starlette(routes=[Route(p, ok, methods=["GET", "POST"]) for p in ("/", "/api/ack", "/webhook/zabbix", "/health")])
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=Guard(inner, list(hosts), "noc", password)),
                             base_url="http://localhost:8000")


def _basic(u: str, p: str) -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{u}:{p}".encode()).decode()}


@pytest.mark.parametrize("host,code", [
    ("localhost:8000", 200), ("127.0.0.1:8000", 200), ("[::1]:8000", 200), ("alert-gateway:8000", 200),
    ("LOCALHOST", 200), ("attacker.example", 400), ("attacker.example:8000", 400), ("127.0.0.1.nip.io", 400),
    ("", 400),
])
async def test_host_allowlist_blocks_dns_rebinding(host, code):
    async with _app() as c:
        assert (await c.get("/", headers={"Host": host})).status_code == code


async def test_host_wildcard_disables_check():
    async with _app(hosts=["*"]) as c:
        assert (await c.get("/", headers={"Host": "anything.example"})).status_code == 200


async def test_basic_auth_when_password_set():
    async with _app(password="pa:ss") as c:
        assert (await c.get("/")).status_code == 401
        assert (await c.post("/api/ack")).status_code == 401
        assert (await c.get("/", headers=_basic("noc", "sai"))).status_code == 401
        assert (await c.get("/", headers=_basic("khac", "pa:ss"))).status_code == 401
        assert (await c.get("/", headers={"Authorization": "Basic !!!not-base64"})).status_code == 401
        assert (await c.get("/", headers={"Authorization": "Bearer x"})).status_code == 401
        assert (await c.get("/", headers=_basic("noc", "pa:ss"))).status_code == 200
        # webhook có token riêng; health cho Docker healthcheck
        assert (await c.post("/webhook/zabbix")).status_code == 200
        assert (await c.get("/health")).status_code == 200


async def test_no_password_keeps_old_behaviour():
    async with _app(password="") as c:
        assert (await c.post("/api/ack")).status_code == 200


def test_real_gateway_with_password():
    r = run("auth")
    assert r["page_no_auth"] == r["api_no_auth"] == r["docs_no_auth"] == r["ack_no_auth"] == 401
    assert r["page_www_auth"].startswith("Basic")
    assert r["page_wrong"] == 401 and r["page_ok"] == 200
    assert r["health_no_auth"] == 200 and r["zabbix_host"] == 200
    assert r["evil_host"] == 400 and r["evil_host_with_auth"] == 400
    assert r["webhook_token_only"] == 200 and r["alerts_sent"] == ["email", "sms", "telegram"]


# ---------- email ----------
def test_email_subject_newline_does_not_break_email():
    from app import formatter
    from app.models import ZabbixAlert

    a = ZabbixAlert.model_validate({"event_id": "1", "status": "PROBLEM", "host": "h",
                                    "trigger": "CPU cao\r\nBcc: attacker@evil.test"})
    subject, _ = formatter.email(a, "MAJOR", 1, False)
    assert "\n" not in subject and "\r" not in subject


# ---------- scenarios/run.py: không chạy lệnh qua shell ----------
def _load_runner():
    path = Path(__file__).resolve().parents[2] / "scenarios" / "run.py"
    spec = importlib.util.spec_from_file_location("scenario_run", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_scenario_runner_never_uses_shell(monkeypatch):
    mod = _load_runner()
    calls = []

    def fake_run(args, **kw):
        assert not kw.get("shell"), "không được dùng shell=True"
        calls.append(args)
        # Tên interface Linux: <16 ký tự, không khoảng trắng/"/"/":" -> "$(reboot)" hợp lệ
        out = "3: $(reboot)@if9    inet 10.20.7.2/29 scope global $(reboot)\n" if "addr" in args else ""
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    mod.SCENARIOS["if-down"]["start"]()
    # Tên interface độc hại đi nguyên văn thành MỘT tham số, không bị thực thi
    assert calls[-1] == ["docker", "exec", "agg-nh01", "ip", "link", "set", "$(reboot)", "down"]

    for key, argv in {
        "bandwidth": ["docker", "exec", "agg-nt01", "pkill", "-f", "fq-rate 80M"],
        "fiber-cut": ["docker", "exec", "olt-nh01", "sh", "-c", "echo 0 > /tmp/onu_offline"],
        "device-down": ["docker", "start", "olt-vg01"],
    }.items():
        mod.SCENARIOS[key]["stop"]()
        assert calls[-1] == argv
