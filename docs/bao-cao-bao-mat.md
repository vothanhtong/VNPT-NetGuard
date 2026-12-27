# Báo cáo kiểm tra bảo mật — VNPT-NetGuard

> **Ghi chú cập nhật 27/12/2026.** Đây là kết quả kiểm tra ngày 11/12/2026; nội dung bên dưới giữ nguyên làm lịch sử. Từ đó đến nay đã thay đổi:
>
> - Xác nhận (ACK) và đóng sự cố trên dashboard bắt buộc đăng nhập bằng tài khoản, kể cả khi `NOC_PASSWORD` để trống. Tên người xử lý lấy từ tài khoản.
> - Mỗi email chỉ được nhập sai mật khẩu 5 lần trong 15 phút. Mật khẩu băm bằng scrypt, phiên đăng nhập hết hạn sau 12 giờ.
> - Yêu cầu thay đổi dữ liệu gửi từ trang web khác bị từ chối (chống CSRF).
> - Bộ test có 148 bài, chạy bằng `make test`.
> - V2 (mật khẩu mặc định của Zabbix, Grafana, Postgres, SNMP community) **vẫn chưa xử lý**, xem lỗi 9 trong `TODO.md`.

Phạm vi: `alert-gateway/` (FastAPI), `docker-compose.yml`, `zabbix/bootstrap.py`,
`grafana/provisioning/`, `scenarios/run.py`, `Makefile`, `.env.example`.
Phương pháp: đọc mã, chạy thử, tái hiện từng lỗ hổng bằng test rồi sửa. Mỗi bản sửa đều có
test hồi quy trong `alert-gateway/tests/test_security.py`. Bộ test golden được giữ nguyên
và vẫn đạt, nên hành vi cũ không đổi.

Thang mức độ: **Nghiêm trọng**: chiếm quyền hệ thống hoặc làm mất cảnh báo. **Cao**: lộ bí mật,
hoặc kẻ tấn công trong mạng LAN có thể vô hiệu hoá chức năng. **Trung bình**: cần thêm điều kiện
mới khai thác được. **Thấp**: phòng thủ chiều sâu.

## 1. Tóm tắt

| # | Lỗ hổng | Mức | Trạng thái |
|---|---------|-----|------------|
| V1 | Mọi cổng dịch vụ publish ra `0.0.0.0` | Nghiêm trọng | **Đã sửa** |
| V2 | Thông tin đăng nhập mặc định (Zabbix `Admin/zabbix`, Grafana, Postgres, SNMP community) | Nghiêm trọng | Khuyến nghị (§4) |
| V3 | Dashboard NOC và các API `/api/*` (gồm `/api/ack`) không xác thực | Cao | **Đã sửa** (bật bằng `NOC_PASSWORD`) |
| V4 | Bot token Telegram bị ghi ra log (httpx INFO in URL `/bot<token>/…`) | Cao | **Đã sửa** |
| V5 | Shell injection trong `scenarios/run.py` qua tên interface lấy từ container | Cao | **Đã sửa** |
| V6 | `make up` sao chép `GATEWAY_TOKEN` công khai từ `.env.example` | Cao | **Đã sửa** |
| V7 | DNS rebinding tới dashboard ở localhost | Trung bình | **Đã sửa** (Host allowlist) |
| V8 | Lộ số điện thoại (PII) qua `/api/events` | Trung bình | Giảm thiểu nhờ V3 |
| V9 | CR/LF trong tên trigger làm hỏng tiêu đề email | Thấp | **Đã sửa** |
| V10 | Image không ghim phiên bản, container chạy root, không có TLS, không giới hạn tần suất | Thấp | Khuyến nghị (§4) |

Đã kiểm tra và **không** phát hiện lỗ hổng:
- **XSS trong `noc.html`/`/alerts`**: mọi chỗ chèn dữ liệu đều đã escape. Tên interface bị lọc LLD `^eth[0-9]+$`.
- **SQL injection**: mọi truy vấn đều dùng tham số.
- **So sánh token webhook**: đã dùng `hmac.compare_digest`.
- **Header injection trong email**: thư viện chuẩn báo `ValueError`. V9 chỉ là lỗi khả dụng, không khai thác được.

## 2. Chi tiết và kịch bản tấn công

### V1 — Cổng publish ra mọi interface (Nghiêm trọng)
**Bằng chứng:** `docker-compose.yml` khai báo `"8080:8080"`, `"8000:8000"`, `"3000:3000"`, `"10051:10051"`
và `"8025:8025"`. Docker hiểu là `0.0.0.0`, đồng thời tự chèn quy tắc iptables nên đi vòng qua tường lửa của host (ufw).

**Kịch bản:** máy demo nối Wi-Fi trường hoặc quán cà phê. Kẻ tấn công cùng mạng quét được `:8080`
và đăng nhập Zabbix bằng `Admin/zabbix` (V2). Từ đó có hai hướng:
- Sửa script JavaScript của media type "NetGuard Gateway" để đọc `GATEWAY_TOKEN`, rồi giả mạo cảnh báo.
- Xoá action để toàn bộ cảnh báo im lặng.

Ngoài ra, kẻ tấn công đọc được hộp thư Mailpit `:8025` và ACK sự cố qua `:8000`.

**Sửa:** mọi cổng chuyển thành `"${BIND_ADDR:-127.0.0.1}:PORT:PORT"`. Đã kiểm chứng bằng `docker compose config`:
mặc định là `host_ip: 127.0.0.1`. Khi cần trình diễn trong LAN thì đặt `BIND_ADDR=0.0.0.0`,
và phải làm §4 trước. Các container vẫn gọi nhau qua mạng nội bộ Docker như cũ.

### V2 — Thông tin đăng nhập mặc định (Nghiêm trọng, chưa sửa trong mã)
**Bằng chứng:**
- `zabbix/bootstrap.py:35` luôn đăng nhập bằng `Admin/zabbix` và không bao giờ đổi mật khẩu.
- `grafana/provisioning/datasources/*.yaml` ghi cứng `username: Admin` / `password: zabbix`.
- File `.env` hiện tại vẫn để `POSTGRES_PASSWORD`, `GRAFANA_PASSWORD` và `SNMP_COMMUNITY` ở giá trị mặc định.

**Kịch bản:** kết hợp với V1 như trên. Riêng SNMP community mặc định cho phép đọc toàn bộ cấu hình
thiết bị mô phỏng.

**Lý do chưa sửa:** đổi mật khẩu Admin cần thêm lời gọi `user.update` trong bootstrap và đồng bộ
với datasource Grafana. Docker đang tắt nên không kiểm thử end-to-end được, và tôi không muốn
đưa vào thay đổi chưa chạy thử. Cách làm nằm ở §4.

### V3 — API và dashboard không xác thực (Cao)
**Bằng chứng:** `/api/ack`, `/api/events`, `/api/tickets`, `/api/noc`, `/` và `/alerts` không kiểm tra
danh tính người gọi.

**Kịch bản:** thiết bị bị cắt cáp lúc 2 giờ sáng. Kẻ phá hoại (hoặc một script lỗi) liên tục gửi
`POST /api/ack` cho các event đang mở. Escalation SMS cho trưởng ca bị dừng, nên sự cố kéo dài mà
không ai được gọi dậy.

**Sửa:** thêm middleware ASGI `Guard` trong `app/security.py`.
- Khi đặt `NOC_PASSWORD`, mọi đường dẫn trừ `/webhook/zabbix` và `/health` phải qua HTTP Basic.
  `/webhook/zabbix` vẫn dùng token riêng.
- So sánh user và mật khẩu bằng `hmac.compare_digest` (thời gian hằng).
- Trình duyệt tự hiện hộp đăng nhập, nên `noc.html` không cần sửa.
- `/health` vẫn mở để `HEALTHCHECK` của Docker hoạt động.
- Khi `NOC_PASSWORD` để trống thì hành vi giữ y như cũ, chỉ ghi cảnh báo vào log lúc khởi động.

### V4 — Bot token lọt vào log (Cao)
**Bằng chứng:** httpx ghi ở mức INFO `HTTP Request: POST https://api.telegram.org/bot<TOKEN>/sendMessage`.
Trong log harness đếm được 9 lần xuất hiện. Ngoài ra, cột `detail` của bảng delivery có thể chứa
URL kèm thông tin đăng nhập SMS gateway.

**Kịch bản:** sinh viên dán `docker compose logs` lên nhóm chat hoặc issue để hỏi lỗi. Người đọc
lấy được token và chiếm bot: đọc toàn bộ lịch sử cảnh báo, gửi tin giả vào nhóm NOC.

**Sửa:**
- `setup_logging()` hạ logger `httpx`/`httpcore` xuống WARNING.
- `RedactFilter` che `bot<id>:<secret>` và `scheme://user:pass@` trên mọi handler.
- `store.add_delivery` lưu `redact(detail)`.
- Test xác nhận log và DB không còn token.

### V5 — Shell injection trong bộ chạy kịch bản (Cao)
**Bằng chứng:** `scenarios/run.py` dựng lệnh dạng chuỗi rồi chạy với `shell=True`. Trong đó có
tên interface lấy từ đầu ra `ip addr` *bên trong container*. Đã tái hiện bằng một demo `echo`:
chuỗi `$(id -un)` bị shell của host thực thi.

**Kịch bản:** một container mô phỏng bị chiếm (ví dụ qua image không ghim phiên bản).
Kẻ tấn công đổi tên interface thành `$(reboot)` hoặc tên tương tự. Lần sau giảng viên chạy
`make scenario`, lệnh đó chạy trên máy host với quyền của người dùng. Đây là đường thoát
từ container ra host.

**Sửa:** `sh()` nhận danh sách argv (chuỗi được tách bằng `shlex.split`) và **không bao giờ**
dùng `shell=True`. `link_set` và `iface_by_ip` dựng argv dạng danh sách. Test giả lập
interface `$(reboot)` và xác nhận nó chỉ được truyền như một đối số thông thường.

### V6 — Token mẫu công khai (Cao)
**Bằng chứng:** `make up` chạy `cp .env.example .env`, nên `GATEWAY_TOKEN=doi-chuoi-bi-mat-nay`
(công khai trên GitHub) trở thành token thật.

**Kịch bản:** khi kết hợp với V1, bất kỳ ai cũng gửi được `POST /webhook/zabbix` để bơm cảnh báo
giả. Hậu quả là spam SMS (tốn tiền) và làm nhiễu NOC.

**Sửa:**
- Khi tạo `.env` lần đầu, Makefile sinh token bằng `openssl rand -hex 24`.
- Gateway ghi cảnh báo nếu token rỗng hoặc trùng giá trị mẫu.
- File `.env` hiện có không bị động tới.

### V7 — DNS rebinding (Trung bình)
**Kịch bản:** người trực NOC mở một trang độc. Trang này đổi DNS của chính nó sang `127.0.0.1`,
sau đó gọi `fetch('/api/ack')` như cùng origin và vượt qua V1.

**Sửa:** `Guard` kiểm tra header `Host` theo `GATEWAY_ALLOWED_HOSTS`. Mặc định cho phép
`localhost`, `127.0.0.1`, `::1` và `alert-gateway`; Host khác nhận 400. Có thể đặt `*` để tắt kiểm tra.

### V8 — PII (Trung bình)
`/api/events` trả về chi tiết delivery có số điện thoại người nhận. Dữ liệu này cần cho vận hành,
nên tôi không che. Sau khi sửa V3 nó đã nằm sau xác thực. Nếu mở cho bên thứ ba, nên che
dạng `+8490****001`.

### V9 — Tiêu đề email (Thấp)
Nếu tên trigger chứa xuống dòng, `smtplib` từ chối gửi và kênh email hỏng *một cách âm thầm*
với cảnh báo đó. Đã sửa bằng cách thay CR/LF trong subject bằng dấu cách (`formatter.py`).

## 3. Cách bật cấu hình an toàn

```env
# .env
BIND_ADDR=127.0.0.1                 # chỉ đổi sang 0.0.0.0 khi đã làm §4
GATEWAY_TOKEN=<openssl rand -hex 24>
NOC_USER=noc
NOC_PASSWORD=<mật khẩu mạnh>
GATEWAY_ALLOWED_HOSTS=localhost,127.0.0.1,::1,alert-gateway   # thêm IP/tên miền nếu truy cập từ xa
```
Đổi `GATEWAY_TOKEN` xong thì chạy lại `make bootstrap`, vì media type Zabbix cũng giữ token này.

## 4. Khuyến nghị cho production (chưa làm)

1. **Đổi mật khẩu Zabbix Admin**: bootstrap gọi `user.update` với `ZBX_ADMIN_PASSWORD`, đồng thời
   cập nhật datasource Grafana qua biến môi trường. Đổi `GRAFANA_PASSWORD`, `POSTGRES_PASSWORD`
   và `SNMP_COMMUNITY` (hoặc chuyển sang SNMPv3 authPriv).
2. **TLS**: đặt reverse proxy (Caddy hoặc nginx) phía trước khi mở ra ngoài. Basic auth qua HTTP thường dễ bị nghe lén.
3. **Bỏ publish cổng 10051** (trapper), vì không có agent nào bên ngoài cần nó.
4. **Ghim phiên bản image** bằng digest. Chạy container non-root với `read_only: true` và `cap_drop: [ALL]`
   (trừ các container mô phỏng cần `NET_ADMIN`).
5. **Giới hạn tần suất** cho `/webhook/zabbix` và `/api/ack` (ví dụ ở reverse proxy).
6. **Phân quyền trong Zabbix**: tham số media type, kể cả token, hiển thị với mọi Zabbix admin.
   Nên tạo user riêng cho gateway, chỉ có quyền đọc problem và ACK.
7. **Xoay vòng bí mật**: bot token Telegram, token gateway, mật khẩu SMS gateway. Lưu trong
   secret store thay vì `.env` khi triển khai thật.
8. **Nhật ký kiểm toán** cho ACK: ghi lại user Basic auth và IP nguồn.

## 5. Kiểm chứng

- `pytest`: 40/40 đạt. Gồm golden test (hành vi không đổi) và `test_security.py`:
  - auth;
  - Host allowlist;
  - `/health` và `/webhook` vẫn công khai;
  - log và DB không chứa token;
  - subject email;
  - runner không dùng shell.
- `pyflakes`: sạch.
- `docker compose config`: cổng bind `127.0.0.1` theo mặc định. Đặt `BIND_ADDR` thì ghi đè được.
- **Chưa** chạy toàn bộ stack Docker, vì daemon đang tắt. Cần chạy `make up && make scenario`
  để xác nhận end-to-end.
