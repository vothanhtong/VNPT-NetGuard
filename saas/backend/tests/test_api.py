import pytest

from tests.conftest import register

pytestmark = pytest.mark.anyio

DEV = {"name": "core-sw-01", "kind": "tcp", "host": "10.0.0.1", "port": 22}


async def test_register_login_me(client):
    await register(client, "a@vnpt.vn")
    r = await client.post("/api/v1/auth/login", json={"email": "A@vnpt.vn", "password": "correct-horse-battery"})
    assert r.status_code == 200
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.json()["role"] == "owner"


async def test_duplicate_email_and_bad_login(client):
    await register(client, "a@vnpt.vn")
    r = await client.post("/api/v1/auth/register",
                          json={"org_name": "Org X", "email": "A@VNPT.vn", "password": "correct-horse-battery"})
    assert r.status_code == 409
    r = await client.post("/api/v1/auth/login", json={"email": "a@vnpt.vn", "password": "wrong-password!"})
    assert r.status_code == 401
    r = await client.post("/api/v1/auth/login", json={"email": "nobody@vnpt.vn", "password": "wrong-password!"})
    assert r.status_code == 401


async def test_requires_token(client):
    assert (await client.get("/api/v1/devices")).status_code == 401
    bad = {"Authorization": "Bearer not-a-jwt"}
    assert (await client.get("/api/v1/devices", headers=bad)).status_code == 401


async def test_device_crud_and_validation(client):
    h = await register(client, "a@vnpt.vn")
    r = await client.post("/api/v1/devices", json={**DEV, "port": None}, headers=h)
    assert r.status_code == 422  # tcp thiếu port
    r = await client.post("/api/v1/devices", json={**DEV, "kind": "http", "host": "not a url"}, headers=h)
    assert r.status_code == 422

    r = await client.post("/api/v1/devices", json=DEV, headers=h)
    assert r.status_code == 201 and r.json()["status"] == "unknown"
    dev_id = r.json()["id"]
    assert (await client.post("/api/v1/devices", json=DEV, headers=h)).status_code == 409

    r = await client.patch(f"/api/v1/devices/{dev_id}", json={"interval_s": 30}, headers=h)
    assert r.json()["interval_s"] == 30
    assert len((await client.get("/api/v1/devices?status=unknown", headers=h)).json()) == 1
    assert (await client.delete(f"/api/v1/devices/{dev_id}", headers=h)).status_code == 204
    assert (await client.get(f"/api/v1/devices/{dev_id}", headers=h)).status_code == 404


async def test_tenant_isolation(client):
    a = await register(client, "a@vnpt.vn", "Org A")
    b = await register(client, "b@vnpt.vn", "Org B")
    dev_id = (await client.post("/api/v1/devices", json=DEV, headers=a)).json()["id"]

    assert (await client.get("/api/v1/devices", headers=b)).json() == []
    assert (await client.get(f"/api/v1/devices/{dev_id}", headers=b)).status_code == 404
    assert (await client.patch(f"/api/v1/devices/{dev_id}", json={"interval_s": 30}, headers=b)).status_code == 404
    assert (await client.delete(f"/api/v1/devices/{dev_id}", headers=b)).status_code == 404
    # Tên trùng ở tenant khác vẫn hợp lệ
    assert (await client.post("/api/v1/devices", json=DEV, headers=b)).status_code == 201


async def test_viewer_is_read_only(client):
    owner = await register(client, "a@vnpt.vn")
    r = await client.post("/api/v1/users", json={"email": "v@vnpt.vn", "password": "viewer-password-1"},
                          headers=owner)
    assert r.status_code == 201 and r.json()["role"] == "viewer"
    tok = (await client.post("/api/v1/auth/login",
                             json={"email": "v@vnpt.vn", "password": "viewer-password-1"})).json()["access_token"]
    v = {"Authorization": f"Bearer {tok}"}
    assert (await client.get("/api/v1/devices", headers=v)).status_code == 200
    assert (await client.post("/api/v1/devices", json=DEV, headers=v)).status_code == 403
    assert (await client.post("/api/v1/users", json={"email": "x@vnpt.vn", "password": "viewer-password-1"},
                              headers=v)).status_code == 403


async def test_channel_secret_is_masked(client):
    h = await register(client, "a@vnpt.vn")
    token = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcd"
    r = await client.post("/api/v1/channels", headers=h, json={
        "name": "NOC", "kind": "telegram", "config": {"bot_token": token, "chat_id": "-100"}})
    assert r.status_code == 201
    assert token not in r.text and r.json()["config"]["bot_token"].endswith("abcd")
    bad = await client.post("/api/v1/channels", headers=h, json={
        "name": "x", "kind": "webhook", "config": {"url": "ftp://x"}})
    assert bad.status_code == 422


async def test_summary_and_health(client):
    h = await register(client, "a@vnpt.vn")
    await client.post("/api/v1/devices", json=DEV, headers=h)
    s = (await client.get("/api/v1/summary", headers=h)).json()
    assert s["devices"]["unknown"] == 1 and s["open_incidents"] == {"critical": 0, "warning": 0}
    assert (await client.get("/readyz")).status_code == 200
    assert "X-Request-ID" in (await client.get("/healthz")).headers
