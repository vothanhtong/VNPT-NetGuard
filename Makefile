.PHONY: up bootstrap reset down clean logs ps test-alert scenario

up:            ## Khởi động toàn bộ hệ thống
	@test -f .env || { cp .env.example .env && \
	  sed -i.bak -e "s/^GATEWAY_TOKEN=.*/GATEWAY_TOKEN=$$(openssl rand -hex 24)/" \
	    -e "s/^DEMO_TOKEN=.*/DEMO_TOKEN=$$(openssl rand -hex 24)/" .env && rm -f .env.bak && \
	  echo 'Đã tạo .env với GATEWAY_TOKEN, DEMO_TOKEN ngẫu nhiên'; }
	docker compose up -d --build

bootstrap:     ## Cấu hình Zabbix (template, host, cảnh báo)
	python3 zabbix/bootstrap.py

reset:         ## Xoá & tạo lại cấu hình Zabbix
	python3 zabbix/bootstrap.py --reset

ps:
	docker compose ps

logs:
	docker compose logs -f alert-gateway

test-alert:    ## Gửi 1 cảnh báo giả vào gateway để thử các kênh
	@curl -s -X POST localhost:8000/webhook/zabbix -H 'Content-Type: application/json' \
	  -H "X-NetGuard-Token: $$(grep ^GATEWAY_TOKEN .env | cut -d= -f2)" \
	  -d '{"event_id":"test-'$$(date +%s)'","status":"PROBLEM","severity":5,"severity_name":"Disaster","host":"test-device","host_ip":"10.0.0.1","trigger":"Canh bao thu nghiem","event_time":"'"$$(date '+%Y.%m.%d %H:%M:%S')"'"}'; echo

scenario:      ## make scenario S=device-down
	python3 scenarios/run.py $(S)

down:
	docker compose down

clean:         ## Xoá cả dữ liệu
	docker compose down -v
