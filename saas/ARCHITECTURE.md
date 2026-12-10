# VNPT-NetGuard SaaS — Tài liệu kiến trúc

> Dịch vụ giám sát và cảnh báo sự cố mạng cho nhiều tổ chức (multi-tenant).
> Mỗi tổ chức tự khai báo thiết bị/dịch vụ cần giám sát (ICMP, TCP, HTTP), ngưỡng cảnh báo
> và kênh nhận cảnh báo (Telegram, Webhook). Hệ thống kiểm tra định kỳ, mở/đóng sự cố
> tự động và gửi thông báo.

## 1. Nguyên tắc thiết kế

| Nguyên tắc | Áp dụng cụ thể |
|---|---|
| **Ít thành phần nhất có thể** | MVP chỉ có 4 tiến trình: `web` (nginx), `api`, `worker`, `postgres`. Không Redis, không Kafka. |
| **Stateless, scale ngang** | `api` và `worker` không giữ trạng thái trong RAM, nên muốn chịu tải hơn chỉ cần tăng số replica. |
| **PostgreSQL làm hàng đợi** | `FOR UPDATE SKIP LOCKED` cho lịch probe và outbox thông báo, nên không cần thêm message broker. |
| **Ràng buộc nằm ở DB** | CHECK cho enum, partial unique index chống trùng sự cố, FK `ON DELETE CASCADE`. |
| **Lõi nghiệp vụ là hàm thuần** | Máy trạng thái thiết bị (`evaluator.py`) không I/O, nên test được đầy đủ. |
| **At-least-once, idempotent** | Outbox pattern và `ON CONFLICT DO NOTHING` đảm bảo worker chết giữa chừng cũng không mất hay nhân đôi sự cố. |

## 2. Kiến trúc hệ thống

```mermaid
flowchart LR
    U[Trình duyệt<br/>React SPA] -->|HTTPS| N[nginx<br/>static + reverse proxy<br/>rate limit]
    N -->|/api/v1| A1[api #1<br/>FastAPI]
    N --> A2[api #N]
    A1 & A2 --> DB[(PostgreSQL)]
    W1[worker #1<br/>scheduler + notifier] & W2[worker #N] --> DB
    W1 & W2 -->|ICMP/TCP/HTTP| T[Thiết bị / dịch vụ<br/>của khách hàng]
    W1 & W2 -->|Telegram / Webhook| C[Kênh cảnh báo]
```

### Luồng một chu kỳ giám sát

```mermaid
sequenceDiagram
    participant W as worker.scheduler
    participant DB as PostgreSQL
    participant T as Thiết bị
    participant N as worker.notifier
    W->>DB: claim thiết bị đến hạn (SKIP LOCKED, đẩy next_check_at)
    W->>T: probe (song song, tối đa N đồng thời)
    W->>DB: 1 transaction: ghi metric + cập nhật trạng thái<br/>+ mở/đóng incident + xếp notifications (outbox)
    N->>DB: claim notifications đến hạn (SKIP LOCKED)
    N->>N: gửi Telegram/Webhook
    N->>DB: sent / pending (backoff 30s→1h) / failed
```

### Máy trạng thái thiết bị

```mermaid
stateDiagram-v2
    [*] --> unknown
    unknown --> up: probe OK
    up --> degraded: OK nhưng trễ > ngưỡng (mở sự cố warning)
    degraded --> up: trễ bình thường (đóng sự cố)
    up --> down: lỗi liên tiếp ≥ fail_threshold (mở sự cố critical)
    degraded --> down
    down --> up: probe OK (đóng sự cố)
    down --> degraded
```

Chống "flapping": lỗi lẻ tẻ dưới `fail_threshold` không đổi trạng thái và không phát cảnh báo.
Mỗi lần chuyển trạng thái chỉ sinh đúng **một** sự kiện mở/đóng, không lặp lại ở mỗi chu kỳ.

## 3. Cấu trúc thư mục

```
saas/
├── ARCHITECTURE.md            # tài liệu này
├── README.md                  # hướng dẫn chạy
├── docker-compose.yml         # db, migrate, api, worker, web
├── .env.example
├── Makefile
├── backend/
│   ├── Dockerfile             # 1 image cho api / worker / migrate
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── migrations/versions/   # migration có phiên bản (Alembic)
│   ├── app/
│   │   ├── main.py            # FastAPI app, middleware request-id + access log, healthz/readyz
│   │   ├── worker.py          # entrypoint worker (scheduler + notifier), tắt êm khi SIGTERM
│   │   ├── schemas.py         # Pydantic: validate input/output API
│   │   ├── core/              # config (env NG_*), security (argon2, JWT), logging JSON
│   │   ├── db/                # models SQLAlchemy 2.0, session async
│   │   ├── api/
│   │   │   ├── deps.py        # xác thực, phân quyền (Reader / Writer)
│   │   │   └── routes/        # auth, devices, incidents, channels
│   │   └── services/          # nghiệp vụ, không phụ thuộc HTTP
│   │       ├── evaluator.py   # máy trạng thái (hàm thuần)
│   │       ├── probes.py      # ICMP / TCP / HTTP
│   │       ├── scheduler.py   # claim + apply_result
│   │       ├── notifier.py    # outbox + retry
│   │       ├── channels.py    # Telegram, Webhook (thêm kênh = thêm 1 hàm)
│   │       └── ssrf.py        # chặn probe/webhook trỏ vào IP nội bộ
│   └── tests/                 # pytest trên PostgreSQL thật
└── frontend/
    ├── Dockerfile             # build Vite -> nginx
    ├── nginx.conf, nginx/     # CSP, rate limit, cache
    └── src/
        ├── api/               # client.ts (fetch + token + lỗi), usePoll.ts, types.ts
        ├── components/        # ui.tsx (Badge, Card, Modal…), DeviceForm.tsx
        └── pages/             # Auth, Dashboard, Incidents, Channels
```

## 4. Lược đồ cơ sở dữ liệu

```mermaid
erDiagram
    organizations ||--o{ users : has
    organizations ||--o{ devices : owns
    organizations ||--o{ channels : owns
    devices ||--o{ metrics : records
    devices ||--o{ incidents : raises
    incidents ||--o{ notifications : triggers
    channels ||--o{ notifications : delivers
    users |o--o{ incidents : acks

    organizations { uuid id PK; text name; timestamptz created_at }
    users { uuid id PK; uuid org_id FK; text email "unique lower()"; text password_hash "argon2"; text role "owner|admin|viewer" }
    devices { uuid id PK; uuid org_id FK; text name "unique per org"; text kind "icmp|tcp|http"; text host; int port; int interval_s; int timeout_ms; int fail_threshold; int latency_warn_ms; bool enabled; text status; int consecutive_failures; timestamptz next_check_at "partial index WHERE enabled" }
    metrics { uuid device_id PK; timestamptz ts PK; bool ok; float latency_ms; text error }
    incidents { uuid id PK; uuid org_id FK; uuid device_id FK; text kind "down|latency"; text severity; text status "open|acked|resolved"; text title; timestamptz opened_at; timestamptz acked_at; timestamptz resolved_at }
    channels { uuid id PK; uuid org_id FK; text kind "webhook|telegram"; jsonb config; text min_severity; bool enabled }
    notifications { bigint id PK; uuid incident_id FK; uuid channel_id FK; text event "opened|resolved|test"; text status "pending|sent|failed"; int attempts; timestamptz next_attempt_at }
```

Các index then chốt:

| Index | Mục đích |
|---|---|
| `ix_devices_due (next_check_at) WHERE enabled` | Scheduler tìm thiết bị đến hạn với O(log n). |
| `uq_incidents_active (device_id, kind) WHERE status <> 'resolved'` | **Bảo đảm ở mức DB**: mỗi thiết bị chỉ có 1 sự cố đang mở cho mỗi loại. |
| `ix_notifications_due (next_attempt_at) WHERE status='pending'` | Notifier quét outbox nhanh, index nhỏ vì chỉ chứa bản ghi chưa gửi. |
| `metrics PK (device_id, ts)` | Truy vấn lịch sử theo thiết bị, theo thời gian. |
| `uq_users_email_lower` | Email không phân biệt hoa thường. |

## 5. API (REST, `/api/v1`)

Xác thực bằng `Authorization: Bearer <JWT>`. Token chứa `sub` (user), `org` (tenant), `role`.
Mọi truy vấn đều lọc theo `org_id` trong token. Truy cập tài nguyên của tenant khác trả **404**
(không phải 403) để không lộ việc tài nguyên đó có tồn tại.

| Method | Endpoint | Quyền | Mô tả |
|---|---|---|---|
| POST | `/auth/register` | công khai | Tạo tổ chức + tài khoản owner, trả token |
| POST | `/auth/login` | công khai | Đăng nhập, trả token |
| GET | `/auth/me` | đã đăng nhập | Thông tin người dùng hiện tại |
| GET | `/users` | viewer | Danh sách thành viên tổ chức |
| POST | `/users` | admin | Thêm thành viên (admin/viewer) |
| GET | `/devices?status=&q=&limit=&offset=` | viewer | Danh sách thiết bị |
| POST | `/devices` | admin | Thêm thiết bị |
| GET | `/devices/{id}` | viewer | Chi tiết |
| PATCH | `/devices/{id}` | admin | Sửa; tắt giám sát sẽ tự đóng sự cố đang mở |
| DELETE | `/devices/{id}` | admin | Xoá (kèm metric, sự cố) |
| GET | `/devices/{id}/metrics?since=&limit=` | viewer | Lịch sử probe |
| GET | `/incidents?status=active\|open\|acked\|resolved&device_id=&before=&limit=` | viewer | Sự cố, phân trang keyset theo `opened_at` |
| POST | `/incidents/{id}/ack` | admin | Xác nhận đã tiếp nhận |
| GET | `/summary` | viewer | Đếm thiết bị theo trạng thái, sự cố theo mức |
| GET | `/channels` | viewer | Danh sách kênh (bí mật được che `••••abcd`) |
| POST | `/channels` | admin | Thêm kênh (validate cấu hình theo loại) |
| DELETE | `/channels/{id}` | admin | Xoá kênh |
| POST | `/channels/{id}/test` | admin | Xếp tin nhắn thử vào outbox (202) |
| GET | `/healthz`, `/readyz` | — | Liveness / readiness (kiểm tra DB) |

Tài liệu OpenAPI tương tác: `/api/docs` (tắt khi `NG_ENV=prod`).

## 6. Kiến trúc giao diện

- **React 18 + TypeScript + Vite**, không dùng thư viện UI hay quản lý state. Bundle khoảng 51 KB gzip.
- **Phân lớp**:
  - `api/client.ts` là nơi *duy nhất* gọi HTTP: gắn token, chuẩn hoá lỗi FastAPI thành câu dễ đọc, tự đăng xuất khi gặp 401.
  - `api/usePoll.ts`: hook lấy dữ liệu và làm mới mỗi 10 giây, **tạm dừng khi tab ẩn** để giảm tải server.
  - `components/`: UI dùng lại được (Badge, Stat, Card, Modal, DeviceForm).
  - `pages/`: mỗi trang là một route hash (`#/`, `#/incidents`, `#/channels`).
- **Phân quyền ở UI** chỉ để ẩn nút (`canWrite`). Quyền thật được kiểm tra ở API.
- Cùng origin với API (nginx proxy `/api`), nên không cần CORS. CSP chặt: `default-src 'self'`.

## 7. Bảo mật

| Rủi ro | Biện pháp |
|---|---|
| Lộ mật khẩu | Argon2id; so sánh với hash giả khi email không tồn tại để thời gian phản hồi như nhau (chống dò tài khoản). |
| Brute-force đăng nhập | nginx `limit_req` 10 lần/phút/IP cho `/auth/*`. |
| Rò dữ liệu giữa tenant | Mọi query lọc theo `org_id` từ token, có test riêng cho việc cô lập tenant. |
| **SSRF** (người dùng nhập host/URL tuỳ ý) | `ssrf.py` phân giải DNS rồi chặn IP không công khai (loopback, 10/8, 169.254.169.254…). Không follow redirect. Bật `NG_ALLOW_PRIVATE_TARGETS` chỉ khi chạy on-prem. |
| Lộ bot token | API không bao giờ trả nguyên văn, chỉ hiện 4 ký tự cuối. |
| Cấu hình sai khi deploy | `NG_ENV=prod` bắt buộc `NG_JWT_SECRET` ≥ 32 ký tự, nếu không thì không khởi động. |
| XSS / clickjacking | React escape mặc định, CSP `default-src 'self'`, `X-Frame-Options DENY`. |
| Container | Chạy bằng user không phải root (uid 10001). |

## 8. Vận hành

- **Log** dạng JSON một dòng, có `request_id` (nhận từ nginx hoặc tự sinh, trả lại qua header `X-Request-ID`). Đưa thẳng vào Loki, ELK hoặc CloudWatch được.
- **Health**: `/healthz` (process sống), `/readyz` (kết nối được DB). Dùng cho healthcheck của LB/K8s.
- **Migration**: Alembic. Service `migrate` chạy trước, `api`/`worker` chỉ khởi động khi migrate thành công.
- **Tắt êm**: worker bắt SIGTERM và hoàn tất lô đang xử lý. Việc dở dang sẽ được worker khác nhặt lại nhờ cơ chế lease.
- **Kiểm thử**: 21 test pytest chạy trên PostgreSQL thật, gồm máy trạng thái, API, phân quyền, cô lập tenant, claim độc quyền, outbox/retry, SSRF và probe TCP thật.

## 9. Lộ trình mở rộng đến hàng triệu người dùng

MVP là một **modular monolith**: các module đã tách rõ nên có thể tách thành service riêng
khi số liệu đo được chỉ ra điểm nghẽn, không phải trước đó.

Ước lượng tải: với chu kỳ 60 giây, **1 triệu thiết bị ≈ 16.700 probe/giây và cùng ngần ấy
dòng metric/giây**. Bảng metric và hàng đợi sẽ là điểm nghẽn đầu tiên, còn API thì chưa.

| Giai đoạn | Dấu hiệu | Việc cần làm |
|---|---|---|
| **0 — MVP** (≤ ~10k thiết bị) | — | Như hiện tại. Postgres managed (RDS/Cloud SQL) có backup và PITR. |
| **1** (~100k thiết bị) | Bảng `metrics` phình to, ghi chậm | Chuyển `metrics` sang **TimescaleDB hypertable** hoặc partition theo ngày, có retention policy (raw 7 ngày, rollup 1h giữ 1 năm). Ghi metric theo lô (`COPY`/multi-row insert). Thêm **PgBouncer**. Thêm read replica cho dashboard. |
| **2** (~1M thiết bị) | Hàng đợi trên Postgres tranh chấp | Tách lịch probe sang **Redis/NATS** (sharding theo `device_id`). Metric đổ vào **ClickHouse** hoặc Timescale cluster qua Kafka/Redpanda. Thêm **SSE/WebSocket** (Redis pub/sub) thay cho polling. |
| **3** (nhiều vùng, mạng nội bộ khách hàng) | Cần giám sát IP private, độ trễ theo vùng | **Probe agent** cài tại mạng khách hàng, kết nối ra ngoài (outbound) tới SaaS. Worker theo vùng địa lý. |
| Bảo mật nâng cao | Khách hàng doanh nghiệp | PostgreSQL **Row-Level Security** làm lớp bảo vệ thứ hai. SSO (OIDC/SAML). Refresh token dạng httpOnly cookie. Audit log. Mã hoá `channels.config` bằng KMS. Billing và quota theo gói. |
| Quan sát hệ thống | Nhiều replica | Prometheus metrics (`/metrics`), OpenTelemetry tracing, cảnh báo SLO. |

Những gì **cố ý chưa làm** trong MVP: SNMP polling (đã có ở phần Zabbix của dự án), refresh
token, quên mật khẩu qua email, multi-org cho một user, biểu đồ lịch sử trên UI (API
`/devices/{id}/metrics` đã sẵn sàng).
