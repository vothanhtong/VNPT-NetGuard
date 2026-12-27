"""Luồng end-to-end của worker trên DB thật: probe -> sự cố -> outbox -> gửi."""

import asyncio
import json

import httpx
import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.services import ssrf
from app.services.evaluator import ProbeResult
from app.services.notifier import claim as claim_notifications
from app.services.notifier import deliver
from app.services.probes import probe_tcp, run_probe
from app.services.scheduler import apply_result, claim_due
from tests.conftest import register

pytestmark = pytest.mark.anyio

FAIL = ProbeResult(ok=False, error="timeout")
OK = ProbeResult(ok=True, latency_ms=5)


async def _setup(client, threshold=2):
    h = await register(client, "a@vnpt.vn")
    await client.post("/api/v1/devices", headers=h, json={
        "name": "olt-01", "kind": "tcp", "host": "127.0.0.1", "port": 9, "fail_threshold": threshold})
    await client.post("/api/v1/channels", headers=h, json={
        "name": "hook", "kind": "webhook", "config": {"url": "http://127.0.0.1:9/hook"}})
    await client.post("/api/v1/channels", headers=h, json={
        "name": "crit-only", "kind": "webhook", "min_severity": "critical",
        "config": {"url": "http://127.0.0.1:9/crit"}})
    return h


async def _rows(sessions, sql):
    async with sessions() as s:
        return (await s.execute(text(sql))).all()


async def test_claim_is_exclusive(client, sessions):
    await _setup(client)
    async with sessions() as s1, sessions() as s2:
        first, second = await claim_due(s1, 10), await claim_due(s2, 10)
    assert len(first) == 1 and second == []  # đã "thuê" -> worker khác không lấy trùng


async def test_down_then_recover_produces_one_incident_and_notifications(client, sessions):
    h = await _setup(client, threshold=2)
    async with sessions() as s:
        [dev] = await claim_due(s, 10)

    for r in (FAIL, FAIL, FAIL, FAIL):  # vượt ngưỡng rồi tiếp tục lỗi
        async with sessions() as s:
            await apply_result(s, dev, r)

    inc = (await client.get("/api/v1/incidents?status=active", headers=h)).json()
    assert len(inc) == 1 and inc[0]["kind"] == "down" and inc[0]["severity"] == "critical"
    # critical -> cả 2 kênh đều nhận, đúng 1 lần
    assert await _rows(sessions, "SELECT event FROM notifications") == [("opened",), ("opened",)]

    ack = await client.post(f"/api/v1/incidents/{inc[0]['id']}/ack", headers=h)
    assert ack.json()["status"] == "acked"

    async with sessions() as s:
        await apply_result(s, dev, OK)
    assert (await client.get("/api/v1/incidents?status=active", headers=h)).json() == []
    events = sorted(e for (e,) in await _rows(sessions, "SELECT event FROM notifications"))
    assert events == ["opened", "opened", "resolved", "resolved"]
    assert len(await _rows(sessions, "SELECT 1 FROM metrics")) == 5
    dev_out = (await client.get("/api/v1/devices", headers=h)).json()[0]
    assert dev_out["status"] == "up" and dev_out["consecutive_failures"] == 0


async def test_warning_skips_critical_only_channel(client, sessions):
    h = await _setup(client)
    await client.patch(f"/api/v1/devices/{(await client.get('/api/v1/devices', headers=h)).json()[0]['id']}",
                       headers=h, json={"latency_warn_ms": 100})
    async with sessions() as s:
        [dev] = await claim_due(s, 10)
    async with sessions() as s:
        await apply_result(s, dev, ProbeResult(ok=True, latency_ms=900))
    rows = await _rows(sessions, "SELECT c.name FROM notifications n JOIN channels c ON c.id = n.channel_id")
    assert rows == [("hook",)]


async def test_notifier_delivers_and_retries(client, sessions):
    await _setup(client, threshold=1)
    async with sessions() as s:
        [dev] = await claim_due(s, 10)
    async with sessions() as s:
        await apply_result(s, dev, FAIL)

    received = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/crit":
            return httpx.Response(500)
        received.append(json.loads(req.content))
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        async with sessions() as s:
            jobs = await claim_notifications(s, 10)
        assert len(jobs) == 2
        for j in jobs:
            async with sessions() as s:
                await deliver(s, http, j, max_attempts=3)

    assert received[0]["event"] == "opened" and "olt-01" in received[0]["text"]
    rows = dict(await _rows(sessions, """SELECT c.name, n.status || ':' || n.attempts
                                         FROM notifications n JOIN channels c ON c.id = n.channel_id"""))
    assert rows == {"hook": "sent:1", "crit-only": "pending:1"}  # lỗi 500 -> chờ retry


async def test_telegram_token_never_reaches_db_or_log(client, sessions, capsys):
    from app.core.logging import setup_logging
    tok = "7012345678:AAHabcdefghijklmnopqrstuvwxyz"
    h = await register(client, "tg@vnpt.vn")
    ch = (await client.post("/api/v1/channels", headers=h, json={
        "name": "tg", "kind": "telegram", "config": {"bot_token": tok, "chat_id": "1"}})).json()
    await client.post(f"/api/v1/channels/{ch['id']}/test", headers=h)
    setup_logging()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(401))) as http:
        async with sessions() as s:
            [job] = await claim_notifications(s, 10)
        async with sessions() as s:
            assert not await deliver(s, http, job, max_attempts=3)
    [(err,)] = await _rows(sessions, "SELECT last_error FROM notifications")
    out = capsys.readouterr().out
    assert "401" in err and "notification failed" in out
    assert tok not in err and tok not in out


async def test_tcp_probe_against_real_socket():
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, httpx.AsyncClient() as http:
        ok = await probe_tcp("127.0.0.1", port, 1)
        assert ok.ok and ok.latency_ms is not None
        server.close()
        await server.wait_closed()
        down = await run_probe(http, "tcp", "127.0.0.1", port, 500)
        assert not down.ok


async def test_ssrf_guard_blocks_private_targets(monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_private_targets", False)
    for host in ("127.0.0.1", "169.254.169.254", "10.1.2.3"):
        with pytest.raises(ssrf.TargetNotAllowed):
            await ssrf.resolve_checked(host)
    async with httpx.AsyncClient() as http:
        r = await run_probe(http, "http", "http://169.254.169.254/latest/meta-data", None, 1000)
    assert not r.ok and "không được phép" in r.error
