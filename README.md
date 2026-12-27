# VNPT-NetGuard

**Mô hình thử nghiệm hệ thống NMS giám sát và cảnh báo sự cố mạng.** Đây là phần demo (Chương 6, mục 6.3 của báo cáo) của đề tài
*“Nghiên cứu tổng quan hạ tầng mạng viễn thông và ứng dụng hệ thống NMS trong giám sát, cảnh báo sự cố mạng tại Trung tâm Hạ tầng VNPT”*.

Hệ thống tự động giám sát 11 thiết bị mạng mô phỏng (Core, MAN-E, OLT, LSW, BTS) ở **Nha Trang, Ninh Hòa và Vạn Giã**. Khi phát hiện sự cố, nó gửi cảnh báo qua **SMS, Email, Telegram** theo mức độ nghiêm trọng, và báo lại khi sự cố đã được khắc phục. Quản lý giao việc cho nhân viên bằng **phiếu xử lý sự cố**, có email và chuông thông báo ở từng bước. Toàn bộ chạy bằng Docker trên một máy tính.

```
 Thiết bị mạng mô phỏng (11 container · Core / MAN-E / OLT, LSW, BTS + GPON)
        │  Zabbix poll: SNMP 10–30 s · ICMP 20 s
        ▼
 ┌────────────────────┐  Webhook JSON   ┌──────────────────────────┐    ┌─► SMS       (CRITICAL, đứt cổng nối trạm)
 │ Zabbix 7.0         │ ──────────────► │ Alert Gateway            │ ───┼─► Telegram  (từ MINOR)
 │ + PostgreSQL 16    │ ◄────────────── │ FastAPI + SQLite         │    └─► Email     (từ WARNING)
 │ trigger · action   │  API: dữ liệu,  │ phân kênh · chống nhiễu  │              │
 └────────┬───────────┘  ACK            │ phiếu sự cố · đo độ trễ  │              ▼
          │                             └────────────┬─────────────┘      Người trực ca
          ▼                                          ▼
       Grafana                               NOC Dashboard (bản đồ, tốc độ, sự cố)
```

> Vị trí và đấu nối trong mô hình **chỉ mang tính minh họa**, không phải sơ đồ mạng thực tế của VNPT Khánh Hòa.

---

## Mục lục

1. [Chạy nhanh](#1-chạy-nhanh)
2. [Các giao diện và cách dùng](#2-các-giao-diện-và-cách-dùng)
3. [Mô hình mạng giả lập](#3-mô-hình-mạng-giả-lập)
4. [Cách hệ thống hoạt động](#4-cách-hệ-thống-hoạt-động)
5. [Ma trận cảnh báo và chống nhiễu](#5-ma-trận-cảnh-báo-và-chống-nhiễu)
6. [Kịch bản thử nghiệm](#6-kịch-bản-thử-nghiệm)
7. [Cấu hình kênh cảnh báo thật](#7-cấu-hình-kênh-cảnh-báo-thật)
8. [Thêm, bớt trạm](#8-thêm-bớt-trạm)
9. [Cấu trúc thư mục](#9-cấu-trúc-thư-mục)
10. [Xử lý lỗi thường gặp](#10-xử-lý-lỗi-thường-gặp)
11. [Hạn chế và hướng mở rộng](#11-hạn-chế-và-hướng-mở-rộng)
12. [Đối chiếu với báo cáo](#12-đối-chiếu-với-báo-cáo)
13. [Tài liệu tham khảo](#13-tài-liệu-tham-khảo)

---

## 1. Chạy nhanh

**Yêu cầu:** Docker Desktop đang chạy (cấp ít nhất 4 GB RAM), Python 3.10 trở lên. Đã chạy thử trên macOS Apple Silicon.

```bash
make up                  # lần đầu: tạo .env từ .env.example kèm GATEWAY_TOKEN, DEMO_TOKEN ngẫu nhiên,
                         # rồi dựng toàn bộ hệ thống (3–5 phút để tải image). Không cần điền gì thêm:
                         # SMS chạy giả lập, Email vào Mailpit
                         # (đừng tự cp .env.example .env trước: make up sẽ bỏ qua bước tạo token)
make bootstrap           # tự cấu hình Zabbix: template, 11 thiết bị, trigger, kênh gửi, leo thang
make create-manager      # tạo tài khoản quản lý đầu tiên, tự nhập mật khẩu (hệ thống không có mật khẩu mặc định)
make test-alert          # gửi thử 1 cảnh báo giả qua các kênh, rồi tự báo khắc phục sau 3 giây
```

Muốn thử nhanh: `make create-demo` tạo 1 quản lý và 2 nhân viên demo, mật khẩu ngẫu nhiên **chỉ in ra một lần**. Quên thì đặt lại bằng `make set-password`.

Sau khoảng 2–3 phút, các thiết bị xuất hiện màu xanh trên NOC Dashboard và trong Zabbix.

| Lệnh | Tác dụng |
|---|---|
| `make up` | Khởi động, hoặc cập nhật sau khi sửa code |
| `make bootstrap` | Cấu hình lại Zabbix; chạy nhiều lần không sao |
| `make reset` | Xóa sạch cấu hình NetGuard trong Zabbix rồi tạo lại |
| `make logs` | Xem log Alert Gateway, kể cả tin SMS giả lập |
| `make create-manager` · `make create-demo` | Tạo tài khoản quản lý · tạo 3 tài khoản demo |
| `make set-password` | Đặt lại mật khẩu một tài khoản |
| `make token` | Đổi `GATEWAY_TOKEN` ở cả Gateway lẫn Zabbix |
| `make backup` | Sao lưu dữ liệu Gateway ra `backups/` (Gateway cũng tự sao lưu trước mỗi lần nâng cấp database) |
| `make test` | Chạy test của Gateway: build và khởi động thật với database trống, database cũ, rồi chạy pytest |
| `make down` | Tắt hệ thống, giữ dữ liệu |
| `make clean` | Tắt và xóa toàn bộ dữ liệu |

---

## 2. Các giao diện và cách dùng

| Giao diện | Địa chỉ | Đăng nhập |
|---|---|---|
| **NOC Dashboard**: màn hình trực ca | http://localhost:8000 | xem tự do; thao tác phải đăng nhập |
| **Phiếu xử lý sự cố** | http://localhost:8000/phieu | tài khoản quản lý hoặc nhân viên |
| **Zabbix**: hệ thống NMS | http://localhost:8080 | `Admin` / `zabbix` (chữ **A** hoa) |
| **Mailpit**: hộp thư nhận email cảnh báo | http://localhost:8025 | không cần |
| **Grafana**: dashboard tùy biến | http://localhost:3000 | `admin` / `admin` |
| Nhật ký sự cố từ Zabbix · API | http://localhost:8000/alerts · http://localhost:8000/docs | không cần |

### 2.1. NOC Dashboard (http://localhost:8000)

Trang tự cập nhật mỗi 5 giây, với các khối từ trên xuống:

| Khối | Hiển thị |
|---|---|
| Thanh chỉ số | Số thiết bị hoạt động, sự cố đang mở, số email đã gửi trong ngày, MTTR |
| Bảng sự cố | Thanh xanh khi bình thường. Khi có lỗi: bảng đỏ lớn, mỗi sự cố một thẻ gồm mức độ, tên máy, đồng hồ đếm thời gian, kênh đã gửi, nút **🔧 Đang khắc phục sự cố**; sau khi bấm thì hiện tên người xử lý và nút **✅ Đã khắc phục sự cố**. Quản lý có thêm nút **Tạo phiếu** để giao việc |
| Cửa sổ báo động | Bật toàn màn hình khi có sự cố mới mức MAJOR hoặc CRITICAL |
| Lưu lượng 15 phút | Biểu đồ chiều xuống của 10 tuyến, có vạch ngưỡng 50 Mbps |
| Bản đồ Khánh Hòa + Nhật ký gửi cảnh báo | Bản đồ: trạm xanh/đỏ; tuyến cáp xanh (tốt), cam (quá tải), đỏ nét đứt (đứt); nút chuyển nhanh **Toàn vùng / Nha Trang / Ninh Hòa / Vạn Giã**; OLT hiện số ONU online; bấm vào trạm để xem chi tiết. Nhật ký: mỗi sự cố và khắc phục ghi rõ kênh đã gửi, kết quả, độ trễ |
| Sơ đồ mạng lưới · vị trí sự cố | Sơ đồ logic Core → MAN-E → truy nhập (như Hình 6.3 của báo cáo), ghi cổng ở hai đầu mỗi tuyến. Khi có sự cố: điểm lỗi được đánh số ①②, tuyến đứt/thiết bị hỏng tô đỏ, thiết bị mất dịch vụ phía sau tô vàng. Bên phải là **Điều phối hiện trường**: trạm cần đến, địa chỉ, cổng cần kiểm tra, việc cần làm, phạm vi ảnh hưởng, nút *Chỉ đường* và *Sao chép phiếu* (dán vào Zalo/SMS gửi kỹ thuật viên) |
| Tốc độ realtime | Mỗi tuyến một thẻ gọn với 2 thanh mức sử dụng (vạch đỏ là ngưỡng). Bấm vào thẻ: cửa sổ chi tiết có 2 đồng hồ kim, trung bình/đỉnh 15 phút, đồ thị lưu lượng, hai đầu tuyến |
| Thiết bị | Mỗi thiết bị một thẻ gọn: trạng thái, CPU, RAM, ping, chấm màu từng cổng. Bấm vào thẻ: cửa sổ chi tiết có uptime, đồ thị CPU/RAM, bảng cổng (nối tới thiết bị nào, lưu lượng), sự cố đang mở |
| Sự cố đang diễn ra + Email nhận cảnh báo | Danh sách sự cố; quản lý thêm/xoá email người nhận ngay trên dashboard (cộng thêm `SMTP_TO` trong `.env`). Người khác không thấy danh sách email |

**Quy trình xử lý sự cố**

1. **Sự cố:** Zabbix phát hiện lỗi, Gateway gửi email `SỰ CỐ` (và SMS/Telegram theo mức độ) tới mọi người nhận.
2. **🔧 Đang khắc phục sự cố:** kỹ thuật viên đăng nhập, bấm nút và nhập ghi chú; tên lấy từ tài khoản. Hệ thống ACK sự cố trong Zabbix (dừng leo thang) và gửi email `ĐANG KHẮC PHỤC` có tên người xử lý.
3. **✅ Đã khắc phục sự cố:** sửa xong, kỹ thuật viên bấm nút. Hệ thống đóng sự cố trong Zabbix, Zabbix báo về và Gateway gửi email `ĐÃ KHẮC PHỤC` có dòng *Người sửa*. Nếu lỗi thật vẫn còn, Zabbix mở sự cố mới và cảnh báo lại (đã thử: khoảng 18 giây với sự cố mất kết nối).

Nếu không ai bấm nút, sự cố vẫn tự đóng khi Zabbix thấy thiết bị hoạt động lại, như trước đây.

**Tạo sự cố demo (trình diễn nhanh)**

Đăng nhập bằng tài khoản quản lý, nút **⚡ Tạo sự cố demo** hiện ở góc trên dashboard: chọn tuyến (hoặc *Ngẫu nhiên*) rồi bấm **Gây sự cố**. Gateway tắt thật cổng đầu tuyến trên thiết bị mô phỏng và yêu cầu Zabbix kiểm tra ngay ("Execute now") thay vì chờ chu kỳ poll 30 giây. Sau khoảng 3 giây SMS/Email đã gửi, khoảng 5 giây cửa sổ báo động bật lên; mọi bước từ Zabbix trở đi là luồng thật. Bấm **Đang khắc phục** rồi **Đã khắc phục** trên sự cố: cổng được nối lại và sự cố đóng, Zabbix không mở lại. Nút **Khôi phục tất cả** trong hộp thoại nối lại mọi tuyến.

- Cần `DEMO_TOKEN` trong `.env` (`make up` tự sinh khi tạo `.env`); để trống thì nút bị ẩn.
- Thiết bị chỉ nhận lệnh từ IP gateway, đúng token, và chỉ bật/tắt cổng dữ liệu `eth1`–`eth9` (`lab/device/ctl.cgi`).
- Sự cố tạo bằng nút không ghi vào `results/ket-qua-thu-nghiem.csv`; số đo cho báo cáo vẫn dùng `scenarios/run.py`.

Mẹo khi trình chiếu:
- Bấm **🔔 Âm báo** để có tiếng bíp khi có sự cố.
- Mở `http://localhost:8000/#alarm` để bật ngay cửa sổ báo động cho sự cố đang có.
- Bản đồ cần Internet để tải nền (Esri Dark Gray).

### 2.2. Zabbix (http://localhost:8080)

| Muốn xem / làm | Vào menu |
|---|---|
| 11 thiết bị, trạng thái SNMP | **Monitoring → Hosts**; lọc theo nhóm `NetGuard/Khu vực Nha Trang`… |
| Sự cố đang xảy ra, xác nhận xử lý | **Monitoring → Problems** → bấm sự cố → **Update** → tích *Acknowledge* |
| Số liệu CPU, RAM, lưu lượng, ONU kèm biểu đồ | **Monitoring → Latest data** → chọn host → **Graph** |
| Đổi ngưỡng cảnh báo | **Data collection → Templates** → `NetGuard Lab Device by SNMP` hoặc `NetGuard OLT GPON by SNMP` → tab **Macros** |
| Quy tắc gửi và leo thang | **Alerts → Actions → Trigger actions** → `NetGuard - Gui canh bao su co` |
| Kênh webhook sang Gateway | **Alerts → Media types** → `NetGuard Gateway` (nút **Test**) |
| Lịch sử gửi cảnh báo | **Reports → Action log** |
| Bản đồ vị trí của Zabbix | **Dashboards** → Edit → Add widget **Geomap** (tọa độ đã có sẵn trong Inventory) |

Giao diện tiếng Việt: biểu tượng người dùng (góc dưới trái) → **Profile** → **Language**.

### 2.3. Mailpit (http://localhost:8025)

Hộp thư giả lập: mọi email cảnh báo và email của phiếu đều vào đây, không gửi ra Internet.
- Tiêu đề thư có dạng `[NetGuard][MỨC] SỰ CỐ / ĐÃ KHẮC PHỤC: thiết bị - sự cố`.
- Dùng ô tìm kiếm để lọc, ví dụ `CRITICAL` hoặc `olt-nh01`. Nút **Xóa** để dọn hộp thư trước khi demo.
- Nếu Chrome đang **tự dịch trang**, nội dung thư sẽ bị dịch sai và dính thành một dòng. Hãy tắt dịch cho trang này.

### 2.4. Phiếu xử lý sự cố (http://localhost:8000/phieu)

| Vai trò | Làm được |
|---|---|
| **Quản lý** | Xem mọi phiếu, lọc theo trạng thái / mức độ / nhân viên; tạo phiếu (từ cảnh báo Zabbix hoặc thủ công); giao và đổi người xử lý; đóng hoặc mở lại phiếu; quản lý tài khoản |
| **Nhân viên** | Chỉ xem và cập nhật phiếu được giao cho mình |

```
Mới tạo → Đã giao → Đã xem → Đang xử lý → Hoàn thành → Đã đóng
                                  ▲            │
                                  └─ Mở lại ───┘  (quản lý, phải ghi lý do)
```

- Nhân viên mở phiếu lần đầu thì phiếu tự chuyển **Đã xem**. **Hoàn thành** bắt buộc nhập nguyên nhân và cách khắc phục.
- **Bắt đầu xử lý** đồng thời xác nhận (ACK) sự cố trong Zabbix để dừng leo thang. Zabbix không phản hồi thì phiếu vẫn chuyển trạng thái và giao diện báo lại.
- Zabbix báo khắc phục thì phiếu chỉ ghi lịch sử và báo chuông; quản lý vẫn phải đóng phiếu. Nếu đóng khi Zabbix còn báo lỗi, hệ thống bắt xác nhận thêm một lần.
- Đổi người xử lý thì phiếu quay về **Đã giao** và người cũ không xem được phiếu nữa.
- Mỗi sự cố chỉ có một phiếu chưa đóng. Tổng thời gian xử lý chỉ tính lúc ở **Đang xử lý**, không tính thời gian chờ quản lý duyệt.

| Sự kiện | Email | Chuông |
|---|---|---|
| Giao phiếu, đổi người | Nhân viên được giao, quản lý | Nhân viên được giao, quản lý, người cũ |
| Đã xem | – | Quản lý |
| Hoàn thành | Quản lý, nhân viên | Quản lý, nhân viên |
| Mở lại, đóng phiếu | Nhân viên | Nhân viên |
| Zabbix báo khắc phục hoặc lỗi lại | – | Quản lý, nhân viên |

“Quản lý” là người giao phiếu; nếu tài khoản đó bị khoá thì gửi cho mọi quản lý còn hoạt động.

**Email gửi lỗi** không ảnh hưởng phiếu. Gateway tự gửi lại sau 30 giây, 1, 2, 4… phút, tối đa 8 lần, và ghi lỗi vào `make logs`. Quản lý xem trạng thái từng thư và bấm **Gửi lại** ở trang chi tiết phiếu. Email cảnh báo sự cố cũng được gửi lại theo cách này.

### 2.5. Cho máy khác trong mạng nội bộ mở phiếu

Mặc định chỉ máy đang chạy hệ thống mở được. Muốn mở bằng điện thoại hoặc máy khác cùng mạng, ví dụ máy này có IP `192.168.1.20`:

1. **Đổi mật khẩu mặc định trước.** `BIND_ADDR` áp dụng cho *mọi* giao diện, gồm cả Zabbix (`Admin`/`zabbix`), Grafana (`admin`/`admin`) và Mailpit (không có mật khẩu, ai cũng đọc được thư).
2. Sửa `.env`:
   ```
   BIND_ADDR=0.0.0.0
   GATEWAY_ALLOWED_HOSTS=localhost,127.0.0.1,::1,alert-gateway,192.168.1.20
   APP_BASE_URL=http://192.168.1.20:8000
   NOC_PASSWORD=<mật khẩu chung để mở dashboard>
   ```
   Có `NOC_PASSWORD` thì trình duyệt hỏi mật khẩu chung (tên `NOC_USER`) trước, sau đó mới tới trang đăng nhập tài khoản.
3. Chạy `docker compose up -d`. Link trong email từ lúc này dùng địa chỉ mới.

Chỉ dùng trong mạng nội bộ tin cậy: kết nối là HTTP, mật khẩu không được mã hoá trên đường truyền. Đừng mở cổng này ra Internet; cần truy cập từ xa thì dùng VPN hoặc đặt sau máy chủ HTTPS.

---

## 3. Mô hình mạng giả lập

Toàn hệ thống có **17 container**: 11 thiết bị mạng mô phỏng và 6 dịch vụ (zbx-postgres, zbx-server, zbx-web, alert-gateway, mailpit, grafana).

```
core-nt01  Core Router · Trụ sở 50 Lê Thánh Tôn, Nha Trang
 ├─ agg-nt01  POP Nha Trang ─┬─ olt-nt01  OLT GPON (128 ONU) → splitter → ONT khách hàng
 │                           └─ asw-vl01  Access Switch · trạm lân cận Vĩnh Lương
 └─ agg-nh01  POP Ninh Hòa  ─┬─ olt-nh01  OLT GPON (96 ONU)  → splitter → ONT
                             ├─ asw-nd01  Access Switch (LSW) · trạm lân cận Ninh Diêm
                             ├─ bts-nh01  Trạm BTS 4G/5G (vô tuyến) → thuê bao di động
                             └─ agg-vg01  POP Vạn Giã ─┬─ olt-vg01  OLT GPON (64 ONU) → splitter → ONT
                                                        └─ asw-dl01  Access Switch · trạm lân cận Đại Lãnh
```

- Core ở Nha Trang nối xuống switch tập trung (POP) của từng khu vực. POP Vạn Giã nối tiếp qua POP Ninh Hòa theo tuyến Quốc lộ 1 hướng Bắc.
- Mỗi POP rẽ 2 nhánh: một xuống OLT phục vụ FTTH, một xuống switch truy nhập (LSW) ở trạm lân cận. POP Ninh Hòa có thêm nhánh thứ ba xuống trạm BTS (vô tuyến).
- Splitter và ONT là thiết bị thụ động hoặc nằm ở nhà khách hàng. NMS theo dõi chúng gián tiếp qua **số ONU online** do OLT báo về.

| Thiết bị | Vai trò | Vị trí giả lập | IP quản lý |
|---|---|---|---|
| core-nt01 | Core Router (IP/MPLS) | Trụ sở 50 Lê Thánh Tôn, Nha Trang | 172.30.0.101 |
| agg-nt01 | Aggregation Switch (MAN-E) | POP Nha Trang, 01 Hùng Vương | 172.30.0.111 |
| olt-nt01 | OLT GPON, 128 ONU | 44 Điện Biên Phủ, Nha Trang | 172.30.0.112 |
| asw-vl01 | Access Switch | Trạm lân cận Vĩnh Lương | 172.30.0.113 |
| agg-nh01 | Aggregation Switch (MAN-E) | POP Ninh Hòa | 172.30.0.121 |
| olt-nh01 | OLT GPON, 96 ONU | Khu vực Ninh Đa | 172.30.0.122 |
| asw-nd01 | Access Switch (LSW) | Trạm lân cận Ninh Diêm | 172.30.0.123 |
| bts-nh01 | Trạm BTS 4G/5G (vô tuyến) | Khu vực Ninh Hiệp | 172.30.0.124 |
| agg-vg01 | Aggregation Switch (MAN-E) | POP Vạn Giã | 172.30.0.131 |
| olt-vg01 | OLT GPON, 64 ONU | Khu vực Vạn Thắng | 172.30.0.132 |
| asw-dl01 | Access Switch | Trạm lân cận Đại Lãnh | 172.30.0.133 |

**Quy hoạch IP**
- Mạng quản lý `172.30.0.0/24`: Zabbix poll SNMP/ICMP qua mạng này, tách riêng khỏi đường truyền dữ liệu. Các dịch vụ dùng `.10` (zabbix-server), `.11` (zabbix-web), `.12` (postgres), `.13` (grafana), `.14` (alert-gateway), `.15` (mailpit).
- Mỗi đường truyền là một mạng `/29` riêng (`10.20.<n>.0/29`; đầu trên `.2`, đầu dưới `.3`).
- Trên mọi thiết bị, `eth0` là cổng quản lý; `eth1`, `eth2`… là cổng uplink/downlink theo `lab/topology.json`.

**Thiết bị mô phỏng:** mỗi thiết bị là một container Alpine Linux chạy **net-snmp**. Nó trả lời các MIB chuẩn (SNMPv2-MIB, IF-MIB), nên Zabbix giám sát nó giống router/switch thật.
- CPU và RAM đo riêng cho từng container (cgroup), nên tạo tải trên một thiết bị không làm thiết bị khác báo động.
- Lưu lượng nền 3–15 Mbps chạy liên tục trên cả 10 tuyến để mô phỏng traffic khách hàng. Lưu lượng do core-nt01 và 3 switch tập trung (agg-nt01, agg-nh01, agg-vg01) phát xuống thiết bị phía dưới bằng iperf3.
- OLT báo tổng số ONU và số ONU online.

> Vì sao không dùng EVE-NG/GNS3? Hai công cụ này cần CPU x86 hỗ trợ ảo hóa lồng (nested virtualization), nên chạy kém trên Mac Apple Silicon.

---

## 4. Cách hệ thống hoạt động

### 4.1. Thu thập dữ liệu

| Thông số | Giao thức / nguồn | Chu kỳ | Phát hiện |
|---|---|---|---|
| Còn kết nối, độ trễ, mất gói | ICMP ping | 20 giây | Thiết bị mất kết nối, mất gói |
| Trạng thái từng cổng | SNMP IF-MIB `ifOperStatus` | 30 giây | Cổng down, đứt cáp |
| Lưu lượng vào/ra từng cổng | SNMP IF-MIB `ifHCInOctets/ifHCOutOctets` | 10 giây | Băng thông vượt ngưỡng |
| CPU, RAM | SNMP NET-SNMP-EXTEND-MIB | 30 giây | Quá tải |
| Số ONU khai báo / online (OLT) | SNMP NET-SNMP-EXTEND-MIB | 30 giây – 5 phút | Đứt cáp quang, hỏng splitter |
| Tên, mô tả, uptime | SNMPv2-MIB | 1 phút – 1 giờ | Nhận dạng, khởi động lại |

- **Tự động phát hiện cổng (Low-Level Discovery):** Zabbix duyệt bảng `ifDescr` mỗi 2 phút và tự tạo item cùng trigger cho mỗi cổng `ethX` tìm được.
- **Template dùng chung:** toàn bộ item, trigger và ngưỡng nằm trong template `NetGuard Lab Device by SNMP`. OLT dùng thêm template `NetGuard OLT GPON by SNMP`.
- **Khởi tạo tự động:** `zabbix/bootstrap.py` gọi Zabbix API để tạo mọi thứ, kể cả tọa độ thiết bị trong Inventory, nên không phải cấu hình tay trên giao diện.

### 4.2. Từ sự cố đến tin nhắn

1. **Thu thập:** Zabbix poll thiết bị và lưu vào PostgreSQL.
2. **So ngưỡng (trigger):** điều kiện đúng thì Zabbix sinh sự kiện PROBLEM có mức độ.
3. **Tương quan (dependency):** trigger CPU, RAM, mất gói, cổng DOWN và băng thông phụ thuộc trigger “mất kết nối” của cùng thiết bị (95 trong 109 trigger). Khi thiết bị chết hẳn, Zabbix chỉ báo một cảnh báo gốc. 14 trigger còn lại không có phụ thuộc: 11 trigger “mất kết nối” (chính là gốc) và 3 trigger “mất ONU hàng loạt” của 3 OLT.
4. **Action:** gửi ngay (bước 1). Nếu sau 3 phút chưa ai ACK, gửi lại với tiêu đề `[ESCALATION]` (bước 2).
5. **Webhook:** media type `NetGuard Gateway` đóng gói sự kiện thành JSON rồi POST sang Alert Gateway, kèm token bí mật.
6. **Phân phối:** Gateway tra ma trận mức độ, lọc nhiễu, mở phiếu sự cố, gửi song song qua các kênh, rồi ghi kết quả và độ trễ.

**Cổng nối tới đâu, đứt thì ảnh hưởng gì:** Gateway tra `lab/topology.json` (`alert-gateway/app/ports.py`) để mỗi cảnh báo cổng ghi rõ cổng đó nối tới thiết bị nào. Với cổng DOWN và thiết bị mất kết nối, tin còn ghi số thiết bị, thuê bao FTTH và trạm BTS phía sau bị mất kết nối:

```
Mẫu SMS:  [MAJOR] agg-nh01: cong eth1->core-nt01 DOWN 10:00:01 AH: 7 thiet bi, 160 FTTH, 1 BTS TK#7
Telegram: Cổng: eth1 uplink → core-nt01 (Core Router (IP/MPLS), Trụ sở VNPT Khánh Hòa)
          Ảnh hưởng: 7 thiết bị (agg-nh01, agg-vg01, olt-nh01, …) · 160 thuê bao FTTH · 1 trạm BTS
```

NOC Dashboard cũng hiện tên thiết bị đầu xa dưới từng cổng (khối **Thiết bị**) và dòng *Ảnh hưởng* trong thẻ sự cố.

**Khi khắc phục:** Zabbix sinh sự kiện RESOLVED cùng mã sự kiện. Gateway đóng phiếu và báo “đã khắc phục” qua đúng các kênh đã báo sự cố, kèm giờ khắc phục và thời gian kéo dài:

```
Mẫu SMS:  [OK] <thiết bị>: Da khac phuc <tên sự cố> luc <giờ khắc phục> (keo dai <thời gian>) TK#<số phiếu>
Ví dụ:    [OK] olt-vg01: Da khac phuc Thiet bi olt-vg01 mat ket noi luc 18:32:10 (keo dai 2m 10s) TK#8
Cổng:     [OK] agg-nh01: cong eth5->bts-nh01 da ket noi lai luc 10:03:11 (keo dai 3m 10s) TK#7
```

---

## 5. Ma trận cảnh báo và chống nhiễu

### 5.1. Trigger và mức độ

| Sự cố | Điều kiện | Mức Zabbix | Mức NetGuard |
|---|---|---|---|
| Thiết bị mất kết nối | 3 lần ping liên tiếp thất bại (khoảng 40–60 giây) | Disaster | CRITICAL |
| Cổng bị down | `ifOperStatus` = 2 | High | MAJOR |
| CPU quá tải | CPU > 80% suốt 1 phút | High | MAJOR |
| Mất ONU hàng loạt | ONU online < 80% số ONU khai báo | High | MAJOR |
| Băng thông vượt ngưỡng | Trung bình 1 phút > 50 Mbps | Average | MINOR |
| RAM quá tải | RAM > 85% suốt 1 phút | Average | MINOR |
| Mất gói | > 20% suốt 2 phút | Warning | WARNING |

Ngưỡng là các macro của template: `{$CPU.UTIL.CRIT}`, `{$MEM.UTIL.MAX}`, `{$IF.BW.MAX}`, `{$ICMP.LOSS.WARN}`, `{$ONU.ONLINE.MIN}`.

### 5.2. Mức độ → kênh gửi (`alert-gateway/routing.yaml`)

| Mức | SMS | Telegram | Email |
|---|---|---|---|
| CRITICAL | Có | Có | Có |
| MAJOR | – | Có | Có |
| MINOR | – | Có | Có |
| WARNING | – | – | Có |
| Đứt cổng nối tới trạm khác (`link_down_extra`) | Có, kể cả khi đã khắc phục | Theo mức | Theo mức |
| Leo thang (chưa ACK sau 3 phút) | Có, tới số trưởng ca | Có | – |
| Đã khắc phục | Theo các kênh đã báo sự cố | Theo các kênh đã báo sự cố | Theo các kênh đã báo sự cố |

Tin SMS đi tới mọi số trong `SMS_TO` (nhiều số cách nhau dấu phẩy), nên thêm số của người quản lý vào đó để nhận cả tin sự cố lẫn tin khắc phục. Sửa file `routing.yaml` rồi chạy `docker compose up -d --build alert-gateway`, không cần sửa code. Thời gian chờ trước khi leo thang lấy từ `ESCALATION_PERIOD` trong `.env`.

### 5.3. Chống nhiễu

| Trường hợp | Nhận biết | Xử lý |
|---|---|---|
| Gửi lại (retry) | Cùng mã sự kiện đã có phiếu | Không gửi lại |
| Trùng lặp | Cùng thiết bị và cùng sự cố đang có phiếu mở | Không gửi |
| Chập chờn (flapping) | Cùng thiết bị và cùng sự cố xảy ra từ lần thứ 4 trong 10 phút (3 lần đầu vẫn gửi) | Ngừng gửi |
| Bão cảnh báo (alarm storm) | Hơn 10 sự cố mới trong 60 giây | Gộp thành 1 tin tổng hợp, **chỉ gửi qua Telegram** |

> **Lưu ý khi chưa cấu hình Telegram:** tin tổng hợp không gửi được, nên từ sự cố thứ 11 trong 60 giây không có kênh nào báo ngay cho người trực (Email và SMS cũng không gửi). Phiếu sự cố vẫn được mở và vẫn hiện trên NOC Dashboard; tin leo thang sau 3 phút vẫn chạy. Kênh dự phòng bằng email là việc cần làm, xem `TODO.md`.

Cảnh báo bị lọc vẫn được lưu và hiện trên dashboard kèm lý do. Mỗi sự cố mới tự mở một **phiếu sự cố**; phiếu tự đóng khi khắc phục. Từ đó hệ thống tính **MTTR**.

---

## 6. Kịch bản thử nghiệm

```bash
python3 scenarios/run.py list
python3 scenarios/run.py device-down     # KB1  tắt OLT Vạn Giã (olt-vg01)                      → CRITICAL
python3 scenarios/run.py if-down         # KB2  down cổng POP Ninh Hòa → trạm Ninh Diêm         → MAJOR + SMS
python3 scenarios/run.py bts-link        # KB2b đứt cổng POP Ninh Hòa → trạm BTS                → MAJOR + SMS
python3 scenarios/run.py uplink-down     # KB2c đứt uplink POP Ninh Hòa → Core (mất cả nhánh)   → MAJOR + SMS
python3 scenarios/run.py bandwidth       # KB3  80 Mbps POP Nha Trang → OLT Nha Trang           → MINOR
python3 scenarios/run.py cpu             # KB4a CPU core-nt01 tăng cao                          → MAJOR
python3 scenarios/run.py mem             # KB4b RAM core-nt01 tăng cao                          → MINOR
python3 scenarios/run.py fiber-cut       # KB6  đứt cáp quang sau OLT Ninh Hòa (40/96 ONU mất)  → MAJOR
python3 scenarios/run.py all             # chạy lần lượt tất cả
python3 scenarios/run.py if-down --hold 240   # giữ sự cố 4 phút, không ACK → thấy leo thang
```

Mỗi kịch bản tạo sự cố, chờ cảnh báo, rồi tự khôi phục (KB5). Script đo các thời gian sau và ghi thêm vào `results/ket-qua-thu-nghiem.csv`:
- thời gian phát hiện;
- thời gian gửi qua từng kênh;
- thời gian nhận thông báo khắc phục.

Kết quả trên mô hình hiện tại: 14 lần chạy trong các ngày 02, 05, 06 và 16/12/2026, đơn vị giây (khớp Bảng 6.3 của báo cáo):

| Kịch bản | Mức | Số lần | Phát hiện | Email | SMS (giả lập) | Báo khắc phục |
|---|---|---|---|---|---|---|
| KB1 mất kết nối (olt-vg01) | CRITICAL | 2 | 48,5–57,1 | 48,5–57,1 | 48,5–57,1 | 3,4–15,7 |
| KB2 cổng xuống trạm Ninh Diêm down | MAJOR | 1 | 7,7 | 7,7 | 7,7 | 25,6 |
| KB2b đứt cổng xuống trạm BTS | MAJOR | 3 | 22,5–24,7 | 22,5–24,7 | 22,5–24,7 | 24,0–25,1 |
| KB2c đứt uplink POP Ninh Hòa | MAJOR | 3 | 10,6–24,3 | 10,7–24,3 | 10,6–24,3 | 24,1–26,0 |
| KB3 băng thông vượt ngưỡng | MINOR | 1 | 34,9 | 34,9 | – | 35,8 |
| KB4a CPU cao | MAJOR | 1 | 55,6 | 55,6 | – | 25,5 |
| KB4b RAM cao | MINOR | 1 | 55,3 | 55,3 | – | 25,2 |
| KB6 đứt cáp quang (olt-nh01) | MAJOR | 2 | 16,3–29,0 | 16,4–29,1 | – | 5,2–25,9 |

- Dấu “–”: ma trận kênh không gửi SMS cho loại sự cố này. Cổng nối tới trạm khác bị đứt (KB2, KB2b, KB2c) thì có gửi SMS nhờ `link_down_extra`.
- Bảng đã loại 3 dòng đo trên mô hình cũ ngày 02/12/2026 (KB1 hai lần, KB2 một lần, với thiết bị olt01 và agg-sw01). Ba dòng này vẫn còn trong tệp CSV.
- Mỗi kịch bản mới chạy 1–3 lần trên một máy tính nên số liệu chỉ mang tính minh họa.

**Demo nhanh:** mở NOC Dashboard, Zabbix **Problems** và Mailpit, rồi chạy `python3 scenarios/run.py fiber-cut`.
- Sau khoảng 16–29 giây: `olt-nh01` chuyển đỏ với nhãn “ONU 55/96”, đồng thời có email **SỰ CỐ**.
- Khoảng 5–26 giây sau khi script khôi phục: có thêm email **ĐÃ KHẮC PHỤC**.

---

## 7. Cấu hình kênh cảnh báo thật

Sửa file `.env` rồi chạy `docker compose up -d alert-gateway`.

**Telegram**
1. Chat với `@BotFather`, gõ `/newbot` và lấy token.
2. Thêm bot vào nhóm trực ca rồi gửi một tin bất kỳ trong nhóm.
3. Mở `https://api.telegram.org/bot<TOKEN>/getUpdates` để lấy `chat.id` (nhóm có dạng `-100…`).
4. Điền `TELEGRAM_BOT_TOKEN` và `TELEGRAM_CHAT_ID`.

**Email.** Mặc định gửi vào Mailpit; hệ thống không tự chuyển sang SMTP thật. Khi chuyển, thư sẽ tới **người thật**, nên trước đó hãy kiểm tra danh sách email nhận trên dashboard và email của từng tài khoản. Với Gmail, điền vào `.env`:
- `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_SECURITY=starttls` (máy chủ dùng cổng 465 thì `SMTP_SECURITY=ssl`)
- `SMTP_USER` = địa chỉ Gmail, `SMTP_PASSWORD` = *App Password* của Google (cần bật xác minh 2 bước), `SMTP_FROM` = cùng địa chỉ Gmail
- `SMTP_TO` = các địa chỉ luôn nhận email **cảnh báo**, cách nhau dấu phẩy. Email của phiếu chỉ gửi cho người liên quan
- `APP_BASE_URL` = địa chỉ người nhận mở được, dùng cho link trong thư (xem mục 2.5)

Quay về Mailpit: đặt lại `SMTP_HOST=mailpit`, `SMTP_PORT=1025`, `SMTP_SECURITY=none`, xoá `SMTP_USER` và `SMTP_PASSWORD`. Không đưa `.env` lên git.

**SMS**
- `SMS_MODE=mock`: không gửi thật, chỉ ghi log (`make logs`).
- `SMS_MODE=android`: cài app **SMS Gateway for Android** (sms-gate.app) lên điện thoại có SIM và bật *Local Server*. Cho điện thoại và máy tính dùng chung Wi-Fi, rồi điền `SMS_GATEWAY_URL`, `SMS_GATEWAY_USER`, `SMS_GATEWAY_PASSWORD`. `SMS_TO` là số trực ca, `SMS_ESCALATION_TO` là số trưởng ca.
- USB 3G/Dcom (Gammu/smstools) chỉ dùng được khi chạy trên máy Linux. Docker Desktop trên Mac không chuyển được thiết bị USB vào container.

---

## 8. Thêm, bớt trạm

`lab/topology.json` là **nguồn duy nhất** cho thiết bị, vị trí, đấu nối và số ONU.

```bash
# 1. Sửa lab/topology.json (thêm device và link)
python3 lab/gen_compose.py   # 2. Sinh lại phần thiết bị trong docker-compose.yml
make up                      # 3. Dựng container mới
make bootstrap               # 4. Thêm host vào Zabbix (host không còn trong topology sẽ bị xóa)
```

Lưu ý:
- Phần giữa hai dòng `# >>> DEVICES` và `# <<< DEVICES` trong `docker-compose.yml` được sinh tự động; đừng sửa tay.
- Nếu đổi tên thiết bị, hãy cập nhật cả `scenarios/run.py`.

---

## 9. Cấu trúc thư mục

```
VNPT-NetGuard/
├── docker-compose.yml           # Toàn bộ hệ thống (phần thiết bị sinh từ topology)
├── .env.example                 # Mẫu cấu hình: token, Telegram, SMTP, SMS, thời gian leo thang
├── Makefile                     # up | bootstrap | create-manager | create-demo | backup | logs | down | clean
├── lab/
│   ├── topology.json            # Thiết bị, vị trí, đấu nối, ONU — nguồn duy nhất
│   ├── gen_compose.py           # Sinh phần thiết bị trong docker-compose.yml
│   └── device/                  # Image thiết bị mô phỏng
│       ├── Dockerfile           # Alpine + net-snmp, iperf3, stress-ng
│       ├── snmpd.conf.tmpl      # SNMP agent: sysName/sysLocation, extend CPU/RAM/ONU
│       ├── metrics.sh           # CPU/RAM theo cgroup, số ONU online
│       ├── ctl.cgi              # Nhận lệnh bật/tắt cổng từ nút “Tạo sự cố demo”
│       └── entrypoint.sh        # Sinh cấu hình, iperf3 server, lưu lượng nền
├── zabbix/
│   ├── bootstrap.py             # Cấu hình Zabbix qua API
│   └── netguard-webhook.js      # Script media type Webhook
├── alert-gateway/
│   ├── routing.yaml             # Ma trận mức độ → kênh, leo thang, ngưỡng chống nhiễu
│   ├── migrations/              # Nâng cấp database (tự chạy khi khởi động, tự sao lưu trước)
│   ├── tests/                   # Test hồi quy (golden) + unit test: pytest
│   └── app/
│       ├── main.py              # Nối thành phần + route: webhook, ACK, NOC API, /alerts
│       ├── config.py            # Đọc biến môi trường và routing.yaml, báo lỗi cấu hình lúc khởi động
│       ├── security.py          # Kiểm tra Host header, chặn CSRF, mật khẩu chung của dashboard, che token trong log
│       ├── pipeline.py          # Xử lý cảnh báo: chống nhiễu → phiếu → phân kênh → gửi
│       ├── auth.py              # Tài khoản, vai trò, đăng nhập
│       ├── workorders.py        # Phiếu xử lý: trạng thái, quyền, lịch sử
│       ├── notify.py            # Ai được báo gì: chuông + email
│       ├── mailer.py            # Hàng đợi email, tự gửi lại khi lỗi
│       ├── migrate.py · cli.py  # Nâng cấp database · lệnh tạo tài khoản, sao lưu
│       ├── models.py            # Payload webhook từ Zabbix
│       ├── noc.py               # Dữ liệu realtime từ Zabbix API (cache dùng chung)
│       ├── correlator.py        # Trùng lặp, flapping, alarm storm
│       ├── demo.py              # Nút “Tạo sự cố demo”: cắt/nối lại cổng trên thiết bị mô phỏng
│       ├── topology.py          # Đọc lab/topology.json
│       ├── ports.py             # Cổng ↔ thiết bị đầu xa, phạm vi ảnh hưởng
│       ├── store.py             # Sự kiện, kết quả gửi, phiếu sự cố, inbox (SQLite)
│       ├── formatter.py         # Nội dung tin Telegram, Email, SMS
│       ├── views.py             # Trang /alerts
│       ├── channels/            # telegram.py · email.py · sms.py (+ retry)
│       └── static/              # noc.html (dashboard) · phieu.html (phiếu) · login.html · ui.css · bell.js
├── grafana/provisioning/        # Tự kết nối Grafana với Zabbix
├── scenarios/run.py             # Kịch bản thử nghiệm và đo thời gian
├── results/                     # ket-qua-thu-nghiem.csv
├── docs/                        # Hướng dẫn khởi động (PDF), ảnh minh họa, tài liệu kiến trúc và bảo mật
├── sms-sim/                     # Điện thoại giả lập nhận SMS, chạy riêng; CHƯA nối vào docker-compose.yml
└── saas/                        # Sản phẩm riêng (nhiều tổ chức), không thuộc mô hình demo này; xem saas/README.md
```

---

## 10. Xử lý lỗi thường gặp

| Hiện tượng | Nguyên nhân · cách xử lý |
|---|---|
| `failed to connect to the docker API` | Docker Desktop chưa chạy. Mở Docker Desktop rồi chạy lại. |
| `Pool overlaps with other one on this address space` | Dải IP trùng với mạng Docker khác trên máy. Đổi `172.30.0.0/24` trong `docker-compose.yml` và `lab/topology.json`, rồi chạy lại `gen_compose.py`. |
| `port is already allocated` | Cổng 8000/8080/8025/3000 đang bị chương trình khác dùng. Tắt chương trình đó hoặc đổi cổng ở mục `ports`. |
| Zabbix báo sai mật khẩu hoặc tài khoản bị tạm khóa | Tên đăng nhập là `Admin` (chữ A hoa). Sau 5 lần sai, chờ khoảng 30 giây. |
| Grafana đăng nhập thất bại | Tài khoản là `admin` / `admin`, không phải tên người dùng máy tính. |
| Thiết bị xám hoặc chưa có interface | Chờ 2–3 phút để Zabbix poll và tự phát hiện cổng. Kiểm tra `docker compose ps`. |
| Bản đồ không có nền | Cần Internet để tải nền bản đồ Esri. |
| Email trong Mailpit lộn xộn, dính một dòng | Chrome đang tự dịch trang. Tắt dịch cho trang này. |
| Không nhận Telegram | Kiểm tra `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` và xem `make logs`. Bot phải được thêm vào nhóm. |
| Bấm nút mà bị báo cần đăng nhập, hoặc chưa có tài khoản | `make create-manager` để tạo quản lý đầu tiên; tài khoản nhân viên do quản lý thêm ở trang **Nhân viên**. |
| Đăng nhập báo sai quá nhiều lần | Chờ 15 phút (giới hạn 5 lần sai cho mỗi email), hoặc nhờ quản lý kiểm tra lại tài khoản. |
| Zabbix không gửi được cảnh báo, log ghi 401 hoặc 503 | Token hai bên lệch nhau hoặc còn để giá trị mẫu. Chạy `make token`. |
| Link trong email không mở được từ máy khác | Đặt `APP_BASE_URL` theo mục 2.5. |
| Muốn xem tin SMS giả lập | `make logs`, tìm dòng `[SMS MOCK]`. |

---

## 11. Hạn chế và hướng mở rộng

**Hạn chế**
- Thiết bị là container mô phỏng, chưa thử với router/switch/OLT thật của Huawei, ZTE, Cisco (các hãng có MIB riêng).
- Quy mô 11 thiết bị, chưa đánh giá hiệu năng ở mức hàng nghìn thiết bị.
- SNMP đang dùng v2c (community dạng chữ thường), chưa dùng SNMPv3. Chưa có SNMP Trap; polling có độ trễ 10–60 giây.
- Vượt ngưỡng băng thông sinh 2 cảnh báo cho cùng một tuyến, ở hai đầu, chưa gộp lại.
- Email mới chỉ gửi vào hộp thư thử nghiệm Mailpit, chưa thử với máy chủ SMTP thật.
- SMS và Telegram chưa thử với SIM và bot thật.
- Khi có bão cảnh báo mà Telegram chưa cấu hình, các sự cố từ thứ 11 trong 60 giây không được báo ngay qua kênh nào (mục 5.3).

**Hướng mở rộng**
- **SNMPv3:** thêm `createUser netguard SHA <pass> AES <pass>` và `rouser netguard priv` vào `snmpd.conf.tmpl`, rồi đổi interface host sang version 3 trong `bootstrap.py`.
- **SNMP Trap:** thêm container `zabbix/zabbix-snmptraps:alpine-7.0-latest`.
- **Thiết bị thật hoặc ảo:** dùng template có sẵn của Zabbix (ví dụ *Cisco IOS by SNMP*); trên máy x86 có thể dùng EVE-NG, GNS3 hoặc containerlab.
- **Tương quan theo tuyến:** gộp cảnh báo hai đầu một đường truyền, và suy ra nguyên nhân gốc theo sơ đồ đấu nối.
- **Streaming Telemetry** (gNMI, NETCONF), **AIOps** dự báo quá tải, nối phiếu sự cố với hệ thống của đơn vị.

---

## 12. Đối chiếu với báo cáo

Số mục dưới đây theo báo cáo thực tập.

| Mục trong báo cáo | Thực hiện trong dự án |
|---|---|
| 2.2, 2.3 Kiến trúc phân lớp, thiết bị (OLT, splitter, ONT, BTS) | Mô hình 3 lớp và lớp GPON trong `lab/topology.json` |
| 2.4, 6.4 Các nhóm sự cố thường gặp | Kịch bản KB1–KB6 |
| 4.1, 4.2 SNMP, ICMP | `lab/device/snmpd.conf.tmpl`, template Zabbix |
| 6.3.1 Mô hình mạng, quy hoạch IP | Mục 3 của README, `lab/topology.json`, `docker-compose.yml` |
| 6.3.2 Cài đặt Zabbix Server | `docker-compose.yml`, `Makefile`, `zabbix/bootstrap.py` |
| 6.3.3 Cấu hình SNMP | `lab/device/snmpd.conf.tmpl` |
| 6.3.4 Template, tự động phát hiện cổng | `zabbix/bootstrap.py` (LLD interface) |
| 6.3.4 Màn hình NOC, bản đồ mạng | NOC Dashboard (bản đồ Khánh Hòa); ngoài ra có Grafana, Zabbix Geomap |
| 6.3.5 Trigger, ngưỡng, phụ thuộc trigger | Macro và dependency trong template (`zabbix/bootstrap.py`) |
| 6.3.5 Giảm cảnh báo trùng, chập chờn, bão cảnh báo | `alert-gateway/app/correlator.py` |
| 6.3.5 Luồng cảnh báo, ma trận mức độ – kênh | Zabbix action → webhook → Gateway; `alert-gateway/routing.yaml` |
| 6.3.5 Email, Telegram, SMS | `alert-gateway/app/channels/` |
| 6.3.5 Leo thang (ACK) | `bootstrap.py` → `ensure_action`; ACK từ NOC Dashboard hoặc phiếu xử lý |
| 6.3.5 Phiếu sự cố tự động, MTTR | `alert-gateway/app/store.py`, trang `/alerts` |
| 6.3.6 Kịch bản, bảng kết quả, sự cố demo | `scenarios/run.py` → `results/ket-qua-thu-nghiem.csv`; `alert-gateway/app/demo.py` |
| 6.3.7 Phiếu xử lý, phân quyền, thông báo | `auth.py`, `workorders.py`, `notify.py`, `mailer.py`; trang `/phieu` |

---

## 13. Tài liệu tham khảo

**Khuyến nghị ITU-T**
- [M.3010 – Telecommunications management network (TMN)](https://www.itu.int/rec/T-REC-M.3010)
- [M.3400 – TMN management functions (FCAPS)](https://www.itu.int/rec/T-REC-M.3400)
- [G.984.1 – GPON: General characteristics](https://www.itu.int/rec/T-REC-G.984.1)

**IETF và OpenConfig**
- [RFC 3411 – Kiến trúc SNMP](https://www.rfc-editor.org/rfc/rfc3411) · [RFC 3416 – Thao tác SNMPv2](https://www.rfc-editor.org/rfc/rfc3416) · [RFC 3414 – SNMPv3 USM](https://www.rfc-editor.org/rfc/rfc3414) · [RFC 3418 – SNMPv2-MIB](https://www.rfc-editor.org/rfc/rfc3418)
- [RFC 2863 – IF-MIB](https://www.rfc-editor.org/rfc/rfc2863) · [RFC 792 – ICMP](https://www.rfc-editor.org/rfc/rfc792) · [RFC 5424 – Syslog](https://www.rfc-editor.org/rfc/rfc5424) · [RFC 3954 – NetFlow v9](https://www.rfc-editor.org/rfc/rfc3954) · [RFC 6241 – NETCONF](https://www.rfc-editor.org/rfc/rfc6241)
- [gNMI Specification](https://www.openconfig.net/docs/gnmi/gnmi-specification/)

**Tài liệu sản phẩm**
- [Zabbix 7.0 Manual](https://www.zabbix.com/documentation/7.0/en/manual): [Low-level discovery](https://www.zabbix.com/documentation/7.0/en/manual/discovery/low_level_discovery), [Trigger dependencies](https://www.zabbix.com/documentation/7.0/en/manual/config/triggers/dependencies), [Escalations](https://www.zabbix.com/documentation/7.0/en/manual/config/notifications/action/escalations), [Webhook](https://www.zabbix.com/documentation/7.0/en/manual/config/notifications/media/webhook), [API](https://www.zabbix.com/documentation/7.0/en/manual/api)
- [Net-SNMP snmpd.conf](http://www.net-snmp.org/docs/man/snmpd.conf.html) · [Telegram Bot API](https://core.telegram.org/bots/api) · [SMS Gateway for Android](https://docs.sms-gate.app/)
- [Nagios](https://www.nagios.org/documentation/) · [LibreNMS](https://docs.librenms.org/) · [FastAPI](https://fastapi.tiangolo.com/) · [Leaflet](https://leafletjs.com/)

**Sách**
- Mani Subramanian, *Network Management: Principles and Practice*, 2nd ed., Pearson, 2010.
- Douglas Mauro, Kevin Schmidt, *Essential SNMP*, 2nd ed., O'Reilly Media, 2005.
