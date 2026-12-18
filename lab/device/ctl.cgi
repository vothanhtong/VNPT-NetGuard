#!/bin/sh
# CGI điều khiển cho nút "Tạo sự cố demo" trên NOC Dashboard (xem alert-gateway/app/demo.py).
# Chạy dưới busybox httpd, chỉ nghe trên IP mạng quản lý (entrypoint.sh).
# Ràng buộc: chỉ POST, chỉ từ IP của alert-gateway, đúng token, chỉ bật/tắt cổng dữ liệu eth1–eth9
# (không bao giờ đụng eth0 = cổng quản lý, nếu không Zabbix mất luôn thiết bị).

reply() { printf 'HTTP/1.0 %s\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n%s\n' "$1" "$2"; exit 0; }

[ "$REQUEST_METHOD" = "POST" ] || reply "405 Method Not Allowed" "POST only"
token_file=/etc/netguard/ctl_token
[ -s "$token_file" ] || reply "403 Forbidden" "disabled"
[ "${REMOTE_ADDR#::ffff:}" = "$(cat /etc/netguard/ctl_allow)" ] || reply "403 Forbidden" "source not allowed"
len=${CONTENT_LENGTH:-0}
case "$len" in ''|*[!0-9]*) reply "400 Bad Request" "length";; esac
[ "$len" -le 512 ] || reply "413 Payload Too Large" "too large"

body=$(head -c "$len")
token='' action='' iface=''
IFS='&'
for kv in $body; do
  case "$kv" in
    token=*) token=${kv#token=} ;;
    action=*) action=${kv#action=} ;;
    if=*) iface=${kv#if=} ;;
  esac
done
unset IFS

[ -n "$token" ] && [ "$token" = "$(cat "$token_file")" ] || reply "403 Forbidden" "bad token"
case "$iface" in eth[1-9]) ;; *) reply "400 Bad Request" "interface must be eth1-eth9" ;; esac
case "$action" in up|down) ;; *) reply "400 Bad Request" "action must be up|down" ;; esac
[ -e "/sys/class/net/$iface" ] || reply "404 Not Found" "no such interface"

ip link set "$iface" "$action" 2>&1 || reply "500 Internal Server Error" "ip link failed"
logger -t netguard-ctl "demo: $iface $action" 2>/dev/null
reply "200 OK" "ok $iface $action"
