# Thiết bị mạng mô phỏng: Linux + SNMP agent (net-snmp)
# Dùng iperf3 / stress-ng / ip link để tạo sự cố cho các kịch bản thử nghiệm.
FROM alpine:3.20

RUN apk add --no-cache net-snmp net-snmp-tools iperf3 stress-ng iproute2 iputils procps tini

COPY snmpd.conf.tmpl /etc/snmp/snmpd.conf.tmpl
COPY metrics.sh /usr/local/bin/netguard-metrics
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /usr/local/bin/netguard-metrics /entrypoint.sh

EXPOSE 161/udp 5201/tcp
ENTRYPOINT ["/sbin/tini", "--", "/entrypoint.sh"]
