#!/bin/sh
# Trả về % CPU hoặc % RAM của chính container (cgroup v2), dùng cho SNMP "extend".
# Nhờ vậy tải tạo ra trên 1 thiết bị không làm các thiết bị khác cùng báo động.
CG=/sys/fs/cgroup

cpu() {
  usage=$(awk '/^usage_usec/ {print $2}' "$CG/cpu.stat")
  up=$(awk '{print $1}' /proc/uptime)
  read -r quota period < "$CG/cpu.max"
  if [ "$quota" = "max" ]; then cpus=$(nproc); else cpus=$(awk -v q="$quota" -v p="$period" 'BEGIN{print q/p}'); fi

  prev=/tmp/netguard-cpu.prev
  if [ -f "$prev" ]; then
    read -r pu pt < "$prev"
    awk -v u="$usage" -v t="$up" -v pu="$pu" -v pt="$pt" -v c="$cpus" 'BEGIN{
      dt=t-pt; if (dt<=0) {print 0; exit}
      v=((u-pu)/1000000)/dt/c*100; if (v<0) v=0; if (v>100) v=100; printf "%.1f\n", v }'
  else
    echo 0
  fi
  echo "$usage $up" > "$prev"
}

mem() {
  cur=$(cat "$CG/memory.current")
  max=$(cat "$CG/memory.max")
  [ "$max" = "max" ] && max=$(awk '/^MemTotal/ {print $2*1024}' /proc/meminfo)
  inactive=$(awk '/^inactive_file/ {print $2}' "$CG/memory.stat")
  awk -v c="$cur" -v m="$max" -v i="${inactive:-0}" 'BEGIN{ printf "%.1f\n", (c-i)/m*100 }'
}

# ── Lớp truy nhập GPON (chỉ OLT): OLT → splitter → ONT khách hàng ──
# Tổng ONU khai báo = ONU_TOTAL; số ONU mất kết nối do sự cố cáp/splitter ghi ở /tmp/onu_offline
# (kịch bản "fiber-cut" ghi file này); thêm 0–2 ONU offline ngẫu nhiên như khách tắt modem.
onu_total() { cat /etc/netguard/onu_total 2>/dev/null || echo 0; }
onu_online() {
  total=$(onu_total)
  [ "$total" -gt 0 ] || { echo 0; return; }
  off=$(cat /tmp/onu_offline 2>/dev/null || echo 0)
  noise=$(( RANDOM % 3 ))
  v=$(( total - off - noise )); [ "$v" -lt 0 ] && v=0
  echo "$v"
}

case "$1" in
  cpu) cpu ;;
  mem) mem ;;
  onutotal) onu_total ;;
  onuonline) onu_online ;;
  *) echo "usage: $0 cpu|mem|onutotal|onuonline" >&2; exit 1 ;;
esac
