#!/bin/sh
set -e

sed -e "s|__COMMUNITY__|${SNMP_COMMUNITY:-netguard}|" \
    -e "s|__NAME__|${DEVICE_NAME:-$(hostname)}|" \
    -e "s|__ROLE__|${DEVICE_ROLE:-Network device}|" \
    -e "s|__LOCATION__|${DEVICE_LOCATION:-Lab}|" \
    /etc/snmp/snmpd.conf.tmpl > /etc/snmp/snmpd.conf

# Số ONU khai báo trên OLT (0 = không phải OLT)
mkdir -p /etc/netguard && echo "${ONU_TOTAL:-0}" > /etc/netguard/onu_total

# Điều khiển demo (nút "Tạo sự cố demo" trên NOC Dashboard): chỉ bật khi có CTL_TOKEN,
# chỉ nghe trên IP mạng quản lý (eth0), CGI chỉ nhận lệnh từ IP gateway (CTL_ALLOW).
if [ -n "${CTL_TOKEN:-}" ]; then
  printf '%s' "$CTL_TOKEN" > /etc/netguard/ctl_token
  printf '%s' "${CTL_ALLOW:-172.30.0.14}" > /etc/netguard/ctl_allow
  chmod 600 /etc/netguard/ctl_token
  mgmt_ip=$(ip -4 -o addr show eth0 | awk '{print $4}' | cut -d/ -f1)
  busybox-extras httpd -p "${mgmt_ip}:8088" -h /srv/ctl
fi
unset CTL_TOKEN

# iperf3 server: cổng 5201 cho kịch bản băng thông, 5202 cho lưu lượng nền
iperf3 -s -D
iperf3 -s -D -p 5202

# Lưu lượng nền (mô phỏng traffic khách hàng, dưới ngưỡng cảnh báo)
#   BG_TRAFFIC_TO có thể là danh sách IP, cách nhau bởi dấu phẩy
#   Khi cổng bị tắt (kịch bản đứt tuyến), iperf3 đang gửi sẽ lặp lỗi và ăn 100% CPU,
#   làm thiết bị báo CPU giả. Vì vậy vòng lặp canh trạng thái cổng: cổng down thì
#   dừng iperf3 và chờ cổng lên lại, như router thật không tốn CPU khi một cổng chết.
for target in $(echo "${BG_TRAFFIC_TO:-}" | tr ',' ' '); do
  (
    sleep 20
    dev=$(ip route get "$target" 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "dev") print $(i + 1)}')
    link_up() { [ "$(cat "/sys/class/net/${dev}/operstate" 2>/dev/null)" = "up" ]; }
    while true; do
      if ! link_up; then sleep 3; continue; fi
      rate=$(( (RANDOM % 13) + 3 ))   # 3–15 Mbps
      # --fq-rate: kernel tự điều tốc (không tốn CPU như -b)
      iperf3 -c "$target" -p 5202 --fq-rate "${rate}M" -t 60 >/dev/null 2>&1 &
      pid=$!
      while kill -0 "$pid" 2>/dev/null; do
        if ! link_up; then kill "$pid" 2>/dev/null; break; fi
        sleep 2
      done
      wait "$pid" 2>/dev/null || sleep 5
    done
  ) &
done

echo "[netguard] ${DEVICE_NAME} (${DEVICE_ROLE}) - SNMP agent starting"
exec snmpd -f -LE3 -C -c /etc/snmp/snmpd.conf
