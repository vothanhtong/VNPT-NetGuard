# VNPT-NetGuard SaaS (MVP)

Dịch vụ giám sát và cảnh báo sự cố mạng cho nhiều tổ chức: FastAPI, PostgreSQL, worker
async và React. Kiến trúc, lược đồ DB, API và lộ trình mở rộng xem trong
[ARCHITECTURE.md](ARCHITECTURE.md).

Phần này độc lập với demo Zabbix ở thư mục gốc (dùng cổng 8088, không trùng cổng nào).

## Chạy bằng Docker

```bash
cd saas
cp .env.example .env
# sửa POSTGRES_PASSWORD (cả trong NG_DATABASE_URL) và đặt NG_JWT_SECRET:
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
# muốn giám sát IP nội bộ (lab 10.x / 192.168.x) thì đặt NG_ALLOW_PRIVATE_TARGETS=true
docker compose up -d --build
```

Mở http://localhost:8088, đăng ký tổ chức, thêm thiết bị và kênh cảnh báo.

Tăng số worker khi có nhiều thiết bị: `docker compose up -d --scale worker=3`.

## Phát triển không cần Docker

Cần PostgreSQL ≥ 13 chạy local và Python 3.12.

```bash
cd saas/backend
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export NG_DATABASE_URL=postgresql+asyncpg://user@localhost:5432/netguard
alembic upgrade head
make -C .. dev-api      # terminal 1 — http://localhost:8000/api/docs
make -C .. dev-worker   # terminal 2
make -C .. dev-web      # terminal 3 — http://localhost:5173 (proxy /api -> :8000)
```

## Test

```bash
cd saas/backend
createdb netguard_test
NG_TEST_DATABASE_URL=postgresql+asyncpg://user@localhost:5432/netguard_test pytest -q
```
