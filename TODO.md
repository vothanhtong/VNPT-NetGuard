# Việc còn lại

Số thứ tự lấy theo danh sách lỗi của đợt kiểm tra ngày 27/12/2026. Lỗi 1–6, 8, 11 và 13 đã sửa.

## Cần làm

- [ ] **Lỗi 7 – `saas`: tài khoản đã xoá vẫn thao tác được** đến khi token hết hạn (mặc định 60 phút).
  `saas/backend/app/api/deps.py`: kiểm tra tài khoản còn tồn tại trong DB ở mỗi yêu cầu.
- [ ] **Lỗi 9 – mật khẩu mặc định:** mật khẩu Zabbix nằm trong `alert-gateway/app/config.py`, `zabbix/bootstrap.py`,
  `grafana/provisioning/datasources/zabbix.yaml`; `.env` còn dùng mật khẩu Postgres và SNMP mặc định.
  Đưa vào `.env` rồi đổi. Phải làm trước khi đặt `BIND_ADDR=0.0.0.0`.
- [ ] **Lỗi 10 – `saas`:** chặn truy cập mạng nội bộ có thể bị lách bằng đổi DNS (`saas/backend/app/services/probes.py`:
  cần kết nối đúng IP đã kiểm tra); cổng 8088 mở ra toàn mạng (`saas/docker-compose.yml`: chỉ mở 127.0.0.1).
- [ ] **Lỗi 12 – `sms-sim/`** chưa nối vào `docker-compose.yml` (README mục 9 đã ghi rõ là chạy riêng).
- [ ] **Bão cảnh báo cần kênh dự phòng (email).** Khi có hơn 10 sự cố mới trong 60 giây, `pipeline.py` chỉ gửi tin tổng hợp qua Telegram.
  Telegram chưa cấu hình thì không kênh nào báo ngay. Cần gửi tin tổng hợp qua email khi Telegram bị tắt hoặc gửi lỗi, kèm test.
- [ ] **Lỗi 14 – `saas`: gửi giá trị null** thì báo sai "Tên thiết bị đã tồn tại". `saas/backend/app/api/routes/devices.py`: kiểm tra null trước.
- [ ] **Lab: cảnh báo sai tên cổng ngay sau khi tạo lại container thiết bị.** SNMP `ifIndex` đổi nhưng Zabbix còn dùng chỉ số cũ
  đến lần tự phát hiện cổng kế tiếp (tối đa 2 phút). Đã gặp: cắt eth2 nhưng báo eth3. Trước khi demo hãy chờ hơn 2 phút sau `make up`.

## Có thể làm thêm

- [ ] Tự nhắc khi phiếu quá hạn (hiện chỉ tô đỏ trong danh sách).
- [ ] Đính kèm ảnh hiện trường vào phiếu.
- [ ] HTTPS cho Gateway nếu dùng ngoài mạng nội bộ.
