# VNPT-NetGuard: Phân tích kiến trúc và refactor Alert Gateway

> **Ghi chú cập nhật 27/12/2026.** Tài liệu này ghi lại đợt refactor ngày 11/12/2026; nội dung bên dưới giữ nguyên làm lịch sử. Từ đó đến nay đã thay đổi:
>
> - Bộ test có 148 bài (lúc refactor là 15), chạy bằng `make test`.
> - Gateway đã có tài khoản, đăng nhập và hai vai trò quản lý, nhân viên. Xác nhận (ACK) và đóng sự cố bắt buộc đăng nhập; xem dashboard vẫn tự do nếu chưa đặt `NOC_PASSWORD`.
> - Đã thêm phiếu xử lý sự cố, chuông, hàng đợi email và nút “Tạo sự cố demo” (`auth.py`, `workorders.py`, `notify.py`, `mailer.py`, `demo.py`).
> - `noc.html` hiện dài 1185 dòng, vẫn chưa tách module.
> - `make up` tự sinh `GATEWAY_TOKEN` và `DEMO_TOKEN` ngẫu nhiên khi tạo `.env`.
> - “Mục 4.5 của đề tài” ở bên dưới nay là mục 6.3.6 của báo cáo, “chức năng 5.1.2” là mục 6.3.5. Bảng đối chiếu đầy đủ ở README, mục 12.

> Phạm vi: phần hệ thống giám sát của đề tài (Zabbix, `alert-gateway/`, `zabbix/`, `lab/`, `scenarios/`).
> Thư mục `saas/` là sản phẩm riêng, có bộ test riêng, nên không nằm trong đợt này.

## 1. Kiến trúc và luồng dữ liệu

```mermaid
flowchart LR
    T[(lab/topology.json<br/>nguồn sự thật duy nhất)]
    T -->|gen_compose.py| DC[docker-compose.yml<br/>11 thiết bị, 10 đường truyền]
    T -->|bootstrap.py| ZA
    T -->|topology.py| GW

    subgraph Lab
      D[Thiết bị mô phỏng<br/>snmpd + iperf3]
    end
    D -->|SNMP / ICMP poll| ZS[Zabbix server]
    ZS --> DB1[(PostgreSQL Zabbix)]
    ZS -->|trigger → action<br/>webhook JS| GW
    ZA[Zabbix API] --- ZS

    subgraph GW[Alert Gateway · FastAPI · 1 process]
      WH["/webhook/zabbix"] --> IN[(inbox)] --> PL[pipeline<br/>chống nhiễu → phiếu → phân kênh]
      PL --> CH[channels<br/>Telegram · Email · SMS]
      PL --> SQ[(SQLite<br/>events · deliveries · tickets)]
      NOC["/api/noc"] --> CACHE[NocService<br/>cache 2s, single-flight]
    end
    CACHE -->|5 lời gọi JSON-RPC| ZA
    NOC --> SQ
    UI[NOC Dashboard<br/>poll 5s/màn hình] --> NOC
    UI -->|ACK| ZA
    SC[scenarios/run.py] -->|docker exec: tạo sự cố| D
    SC -->|đo thời gian| SQ
```

**Luồng một sự cố:**

1. Thiết bị có sự cố (ví dụ `ip link set eth3 down`).
2. Zabbix poll SNMP/ICMP, trigger chuyển sang PROBLEM.
3. Action chạy script `netguard-webhook.js` để gửi sang gateway.
4. Gateway lưu webhook vào **inbox**, trả 200 cho Zabbix, sau đó xử lý nền: kiểm tra retry/trùng/flapping/storm, mở phiếu, chọn kênh theo `routing.yaml`, gửi song song các kênh và ghi kết quả từng kênh.
5. Nếu chưa ACK sau `ESCALATION_PERIOD`, Zabbix gửi bản `[ESCALATION]`, gateway chuyển tới SMS trưởng ca.
6. Khi hết sự cố, gateway nhận RESOLVED, đóng phiếu và báo khắc phục qua đúng các kênh đã báo sự cố.

**Điểm mạnh của thiết kế gốc (giữ nguyên):**
- `topology.json` là nguồn dữ liệu duy nhất cho compose, Zabbix và gateway.
- Tương quan sự cố dùng trigger dependency của Zabbix.
- Lỗi một kênh không làm hỏng các kênh khác.
- Mỗi sự kiện đều được ghi nhật ký gửi để đo độ trễ (phục vụ mục 4.5 của đề tài).

## 2. Các vấn đề đã tìm thấy

Mức độ: **P1**: mất hoặc sai cảnh báo · **P2**: hiệu năng, khả năng mở rộng · **P3**: lỗi nhỏ, bảo trì.
Mọi lỗi có ghi "đã chứng minh" đều có test tái hiện chạy **trên code gốc** trước khi sửa.

| # | Mức | Vấn đề | Bằng chứng | Đã xử lý |
|---|---|---|---|---|
| 1 | **P1** | **Mất tin khắc phục.** RESOLVED tới khi tin PROBLEM còn đang gửi (sự cố ngắn hoặc kênh chậm) thì phiếu chưa kịp đánh dấu `notified`. Gateway ghi `not-notified` và không gửi tin khắc phục, nên trực ca nhận tin sự cố qua 3 kênh nhưng không bao giờ biết sự cố đã hết. | Đã chứng minh: `test_resolved_during_problem_delivery_is_still_notified` | `pipeline.py`: RESOLVED chờ tin PROBLEM cùng event gửi xong (tối đa 30s). |
| 2 | **P1** | **Mất cảnh báo khi gateway khởi động lại.** Webhook trả 200 *trước khi* lưu gì cả; xử lý chạy ở BackgroundTasks trong RAM. Nếu restart hoặc OOM đúng lúc đó, cảnh báo biến mất, mà Zabbix đã nhận 200 nên không gửi lại. | Đọc code: `main.py` cũ, `bg.add_task(process…)` | Bảng `inbox`: lưu trước khi trả 200, khởi động thì phát lại phần chưa xong (at-least-once). |
| 3 | **P1** | **Không thử lại khi gửi lỗi.** Telegram 429/5xx hoặc mạng chập chờn một lần là mất tin. | Đọc code | `channels/_http.py`: retry 3 lần cho lỗi mạng/429/5xx, tôn trọng `Retry-After`. Không retry 4xx. |
| 4 | **P2** | **Mỗi màn hình NOC tải lại toàn bộ dữ liệu Zabbix.** Mỗi lần poll (5s) gọi 5 lời gọi Zabbix, trong đó có `history.get` tới 20.000 điểm. N màn hình = N lần tải đó. | Đã đo: 10 màn hình đồng thời = **51** lời gọi Zabbix | `NocService`: một bản chụp dùng chung trong 2s, single-flight, gọi song song các truy vấn độc lập. Còn **6** lời gọi. |
| 5 | **P2** | **N+1 query, thiếu index, chạy đồng bộ trong event loop.** `list_events` chạy 1 truy vấn cho *mỗi* sự kiện vào bảng `deliveries`, mà bảng này không có index. Truy vấn đồng bộ này chặn event loop, nên chặn cả webhook cảnh báo. | Đã đo ở 20.000 sự kiện: `/api/noc` **36 ms → 0,19 ms** (x193), `/alerts` **72 → 0,34 ms**, kiểm tra trùng/flapping **1,3 → 0,02 ms** | 1 truy vấn JOIN, thêm 5 index, SQLite WAL. |
| 6 | **P2** | **Nhiều request đồng thời cùng gọi `user.login` vào Zabbix**, mỗi lần tạo một phiên mới. | Đọc code | Khoá đăng nhập; chỉ request đầu tiên xoá token hết hạn. |
| 7 | **P3** | **Phiếu vừa mở hiện thời lượng `-1s`.** `strftime('%s','now')` của SQLite làm tròn xuống giây, trong khi `opened_at` có phần thập phân. | Phát hiện khi chạy golden test lặp lại | Truyền `now` từ Python. |
| 8 | **P3** | **Gõ sai tên kênh trong `routing.yaml` bị bỏ qua âm thầm** (`skipped`), và chỉ lộ ra khi có sự cố thật. | Đọc code | Validate khi khởi động; sai thì gateway không chạy và báo rõ lỗi. |
| 9 | **P3** | **Khi Zabbix chưa có host** (chưa chạy bootstrap), gateway vẫn gọi `item.get`/`trigger.get` với `hostids: []`. Zabbix hiểu đó là *mọi host* nên kéo về toàn bộ hệ thống. | Đọc code | Không gọi khi danh sách host rỗng. |
| 10 | P3 | **SMS đã gửi thành công vẫn bị ghi `failed`** nếu SMS Gateway trả body không phải JSON. | Đọc code | Bắt lỗi parse JSON riêng. |

### Vấn đề bảo trì

- **`main.py` gánh quá nhiều việc** (258 dòng): model dữ liệu, logic phân kênh và chống nhiễu, gửi tin, route HTTP và cả HTML của trang `/alerts`. Không thể test riêng logic cảnh báo nếu không dựng HTTP.
- **Phụ thuộc sai chiều:** `ports.py` (logic đấu nối) import dữ liệu từ `noc.py` (dashboard). Chỉ muốn dùng `ports` cũng phải nạp cả client Zabbix.
- **Logic lặp lại:** kiểm tra "kênh đã cấu hình chưa" viết hai nơi (trong từng kênh và trong `/api/noc`). Mô tả cổng `describe()` (có duyệt cây) bị tính lại 4–6 lần cho mỗi cảnh báo.
- **Thêm kênh mới phải sửa chuỗi `if/elif`** trong pipeline.
- **Trạng thái toàn cục khởi tạo lúc import** (mở DB, đọc file) nên khó test.
- **Không có test nào** cho thành phần lõi của hệ thống.

## 3. Chiến lược refactor

1. **Khoá hành vi trước khi sửa.** `tests/harness.py` chạy gateway **thật** (uvicorn) và giả lập Telegram, SMS Gateway, SMTP, Zabbix API. Harness bắn 29 webhook (kể cả một webhook sai token) bao phủ mọi nhánh: CRITICAL, retry, duplicate, cổng DOWN kèm `link_down_extra`, leo thang, khôi phục, WARNING, kênh lỗi, RESOLVED không có phiếu, INFO, flapping, alarm storm, `/api/noc`, ACK. Toàn bộ tin gửi ra ngoài và mọi API được chụp vào `tests/golden/golden.json` **từ code gốc**. Golden đã được chạy 3 lần liên tiếp trên code gốc để chắc chắn ổn định.
2. **Viết test cho lỗi trước khi sửa:** test race và test tải NOC đều thất bại trên code gốc.
3. **Refactor từng lớp:** topology → ports → models → store → channels → pipeline → noc → main. Sau mỗi bước chạy lại golden.
4. **Không đổi giao diện bên ngoài:** URL, JSON trả về, nội dung tin Telegram/Email/SMS, biến môi trường và schema SQLite đều giữ nguyên. Schema chỉ *thêm* bảng/index nên DB cũ trong volume dùng tiếp được.

### Cấu trúc sau refactor (`alert-gateway/app/`)

| File | Trách nhiệm |
|---|---|
| `main.py` | Nối các thành phần (lifespan, `app.state`) và khai báo route. Không chứa logic nghiệp vụ. |
| `pipeline.py` | **Mới.** Xử lý cảnh báo: PROBLEM / ESCALATION / RESOLVED, chống nhiễu, phiếu, phân kênh. |
| `models.py` | **Mới.** `ZabbixAlert`, trong đó `port` được tính một lần (`cached_property`). |
| `topology.py` | **Mới.** Đọc `topology.json` một lần, dùng chung cho `ports` và `noc`. |
| `views.py` | **Mới.** HTML trang `/alerts`. |
| `channels/` | Registry `CHANNELS` + `Outgoing`. Mỗi kênh có `deliver()` và `status()`. `_http.py` lo retry. |
| `store.py` | Thêm index, truy vấn gộp, inbox, WAL, sửa thời lượng âm. |
| `noc.py` | `ZabbixClient` (khoá đăng nhập) + `NocService` (cache) + hàm chuyển đổi tách nhỏ. |
| `config.py` | Validate `routing.yaml`. Cấu hình Zabbix và cache gom về một chỗ. |

## 4. Kết quả kiểm chứng

- **15/15 test qua**, gồm:
  - golden: hành vi trùng khớp code gốc;
  - 2 test hồi quy cho lỗi #1 và #4;
  - 12 unit test cho retry, inbox (gồm cả phát lại sau khi khởi động), validate cấu hình, khoá đăng nhập và tự đăng nhập lại Zabbix, cache NOC (single-flight, nhớ lỗi, xoá cache sau ACK), thời lượng phiếu.
- `pyflakes` sạch.
- Chạy: `cd alert-gateway && pip install -r requirements-dev.txt && pytest`

### Thay đổi hành vi có chủ đích

Đây đều là sửa lỗi hoặc tăng độ tin cậy. Mọi luồng khác giữ nguyên từng byte.

| Thay đổi | Ảnh hưởng thực tế |
|---|---|
| RESOLVED chờ tin PROBLEM đang gửi | Trực ca luôn nhận tin khắc phục. |
| Retry 429/5xx/lỗi mạng | Kênh lỗi vĩnh viễn ghi `failed` chậm hơn khoảng 1,5s. |
| Inbox at-least-once | Nếu gateway chết *giữa lúc đang gửi*, lần khởi động sau có thể gửi lại tin đó (thừa một tin còn hơn mất một tin). PROBLEM gửi lại bị lọc `retry` như cũ. |
| Dữ liệu NOC dùng chung 2s | Dashboard poll 5s nên không nhận thấy khác biệt. Chỉnh bằng `NOC_CACHE_SECONDS`, đặt `0` để tắt cache. ACK xoá cache ngay. |
| `routing.yaml` sai tên kênh | Gateway không khởi động được (trước đây khởi động bình thường nhưng âm thầm không gửi). |
| `limit` của `/api/events`, `/api/tickets` | Giới hạn 1–10.000 (trước đây không giới hạn). |

## 5. Chưa xử lý (cần quyết định)

| Vấn đề | Rủi ro | Đề xuất |
|---|---|---|
| **`/api/ack`, `/api/*` và dashboard không có xác thực** | Ai vào được mạng là có thể **ACK sự cố, làm dừng leo thang SMS trưởng ca**, và xem toàn bộ nhật ký. Chấp nhận được trong lab, không chấp nhận được khi vận hành thật. | Thêm đăng nhập cho dashboard (session cookie), hoặc đặt sau reverse proxy có xác thực. Việc này đổi trải nghiệm dùng nên cần bạn quyết định. |
| Mật khẩu mặc định (`Admin/zabbix`, `GATEWAY_TOKEN=doi-chuoi-bi-mat-nay`) | Lộ toàn quyền Zabbix | `make up` tự sinh token ngẫu nhiên; bootstrap đổi mật khẩu Admin. |
| Dữ liệu tăng vô hạn; `stats()` quét toàn bảng ở mỗi lần poll | Chậm dần sau vài tháng (O(N)) | Chính sách lưu trữ (ví dụ giữ 90 ngày) + bảng tổng hợp theo ngày. |
| Chỉ chạy được 1 process | Không scale ngang được (đủ cho một trung tâm NOC) | Khi cần: chuyển SQLite sang PostgreSQL (đã có sẵn cho Zabbix), cửa sổ storm sang Redis. |
| Container chạy bằng root | Giảm lớp phòng thủ | Chuyển sang user thường, cần chuyển quyền sở hữu volume `gateway-data` cũ. |
| `noc.html` 567 dòng JS viết liền | Khó sửa | Tách module JS khi giao diện cần mở rộng. |
| Client Zabbix lặp lại trong `bootstrap.py` | Thấp | Giữ nguyên: bootstrap cố ý chỉ dùng thư viện chuẩn để chạy trên máy host không cần cài gói. |

## 6. Điều tra sự cố: "tắt olt-vg01 nhưng không nhận SMS"

### Kết luận

| # | Nguyên nhân | Kiểm chứng | Xử lý |
|---|---|---|---|
| A | **Cấu hình:** `.env` đặt `SMS_MODE=mock`. Gateway chỉ ghi log `[SMS MOCK]` mà không gửi gì ra ngoài, nhưng vẫn lưu trạng thái `ok`, nên nhật ký hiện "SMS ✓ đã gửi". `TELEGRAM_BOT_TOKEN` cũng trống, nên Telegram bị bỏ qua. | Đọc `.env` thật | Không sửa code. Muốn nhận SMS thật thì đặt `SMS_MODE=android` và cài app SMS Gateway trên điện thoại. |
| B | **Lỗi code (có từ bản gốc): phiếu mồ côi làm thiết bị im lặng vĩnh viễn.** Chỉ cần mất một tin RESOLVED là phiếu cũ nằm OPEN mãi. Từ đó mọi lần thiết bị down đều bị lọc `duplicate`: không có SMS, Telegram hay Email, và tin khắc phục cũng bị đánh dấu `not-notified`. | Tái hiện trên gateway thật với cả code gốc (git HEAD) lẫn code hiện tại: `tests/harness.py lost_recovery` | Đã sửa (bên dưới). |

### Nguyên nhân gốc của lỗi B

Bộ lọc trùng lặp dựa vào trạng thái phiếu trong SQLite của gateway và **giả định tin RESOLVED luôn tới**. Giả định này sai. Các đường làm mất tin RESOLVED:
- `make reset` xoá host;
- gateway không phản hồi lâu hơn số lần Zabbix thử gửi lại (bootstrap không cấu hình `maxattempts`);
- đổi `GATEWAY_TOKEN` khiến Zabbix nhận lỗi 401.

Trong khi đó, mọi trigger NetGuard dùng chế độ *Single problem event* (`bootstrap.py` không đặt `type`): Zabbix chỉ sinh event PROBLEM mới khi event cũ đã OK. Vì vậy, phiếu OPEN có cùng host+trigger nhưng khác event thì gần như chắc chắn là phiếu mồ côi, không phải sự cố trùng thật.

### Bản sửa

Khi gặp phiếu nghi trùng, `pipeline._release_orphans` hỏi Zabbix (`problem.get`) với thời gian chờ tối đa 5 giây:

| Zabbix trả lời | Hành động |
|---|---|
| Event cũ đã hết | Đóng phiếu cũ với trạng thái **`STALE`** (không tính vào MTTR), xử lý cảnh báo mới bình thường. |
| Event cũ vẫn mở | Vẫn chặn là `duplicate` (giữ chức năng 5.1.2). |
| Lỗi, timeout, treo | **Vẫn gửi cảnh báo**, không đóng phiếu nào. Thừa một tin còn hơn im lặng khi mất kết nối thiết bị. |

### Trường hợp biên đã kiểm chứng bằng test

- Zabbix treo: cảnh báo không bị giữ quá 5 giây.
- Zabbix gửi lại cùng event đúng lúc gateway đang chờ xác minh: chỉ gửi 1 lần. Sau khi chờ Zabbix, gateway chạy lại toàn bộ bước kiểm tra, nên bản sau bị lọc `retry`.
- Hai webhook cùng phát hiện một phiếu mồ côi: chỉ đóng và ghi log một lần.
- Phiếu `STALE` không làm sai MTTR và số phiếu đang mở.
- Khi không cấu hình kiểm tra Zabbix, hành vi giống hệt bản cũ.

### Trường hợp biên còn lại (chưa đổi, cần lưu ý)

- **Flapping:** chạy `make scenario S=device-down` 4 lần trong 10 phút thì lần thứ 4 bị lọc `flapping` và **không gửi kênh nào**. Đây là chức năng theo thiết kế, nhưng dễ bị nhầm là lỗi khi thử nghiệm.
- **Leo thang vẫn lọt qua khi đang có phiếu mồ côi** (đọc code, chưa có test): `_escalation` không qua bộ lọc, nên trưởng ca có thể nhận SMS leo thang cho một sự cố mà trực ca chưa từng được báo. Bản sửa B loại bỏ tình huống gốc này.
- **Phiếu mồ côi chỉ được dọn khi cùng trigger báo sự cố lần sau.** Nếu không có lần sau, phiếu nằm OPEN và số "phiếu đang mở" bị cao hơn thực tế. Nên thêm một tác vụ đối soát định kỳ với `problem.get`.
- Nên đặt `maxattempts` và `attempt_interval` cho media type trong `bootstrap.py` để Zabbix thử lại lâu hơn khi gateway khởi động lại. Cần kiểm tra giới hạn của Zabbix 7.0 khi chạy lab.
