.PHONY: up bootstrap token reset down clean logs ps test-alert scenario create-manager create-demo set-password migrate backup test test-startup

up:            ## Khởi động toàn bộ hệ thống
	@test -f .env || { cp .env.example .env && \
	  sed -i.bak -e "s/^GATEWAY_TOKEN=.*/GATEWAY_TOKEN=$$(openssl rand -hex 24)/" \
	    -e "s/^DEMO_TOKEN=.*/DEMO_TOKEN=$$(openssl rand -hex 24)/" .env && rm -f .env.bak && \
	  echo 'Đã tạo .env với GATEWAY_TOKEN, DEMO_TOKEN ngẫu nhiên'; }
	docker compose up -d --build

bootstrap:     ## Cấu hình Zabbix (template, host, cảnh báo)
	python3 zabbix/bootstrap.py

token:         ## Tạo GATEWAY_TOKEN mới, cập nhật cả gateway lẫn Zabbix
	@test -f .env || { echo 'Chưa có .env: chạy `make up` trước'; exit 1; }
	@tok=$$(openssl rand -hex 24); if grep -q '^GATEWAY_TOKEN=' .env; then \
	  sed -i.bak -e "s/^GATEWAY_TOKEN=.*/GATEWAY_TOKEN=$$tok/" .env && rm -f .env.bak; \
	  else echo "GATEWAY_TOKEN=$$tok" >> .env; fi
	docker compose up -d alert-gateway
	python3 zabbix/bootstrap.py

create-manager: ## Tạo tài khoản quản lý (tự nhập mật khẩu)
	docker compose exec alert-gateway python -m app.cli create-manager

create-demo:   ## Tạo tài khoản demo, mật khẩu ngẫu nhiên in ra màn hình
	docker compose exec alert-gateway python -m app.cli create-demo

set-password:  ## Đặt lại mật khẩu một tài khoản
	docker compose exec alert-gateway python -m app.cli set-password

migrate:       ## Nâng cấp DB (gateway cũng tự làm khi khởi động; luôn sao lưu trước)
	docker compose exec alert-gateway python -m app.cli migrate

backup:        ## Sao lưu DB của gateway ra thư mục backups/ trên máy này
	@mkdir -p backups && docker compose exec alert-gateway python -m app.cli backup && \
	  docker compose cp alert-gateway:/data/backups/. backups/

reset:         ## Xoá & tạo lại cấu hình Zabbix
	python3 zabbix/bootstrap.py --reset

ps:
	docker compose ps

logs:
	docker compose logs -f alert-gateway

test-alert:    ## Gửi 1 cảnh báo giả vào gateway để thử các kênh, rồi tự báo khắc phục (không để lại phiếu mở)
	@id=test-$$(date +%s); tok=$$(grep ^GATEWAY_TOKEN= .env | cut -d= -f2); \
	send() { curl -sS -X POST localhost:8000/webhook/zabbix -H 'Content-Type: application/json' -H "X-NetGuard-Token: $$tok" \
	  -d "{\"event_id\":\"$$id\",\"status\":\"$$1\",\"severity\":5,\"severity_name\":\"Disaster\",\"host\":\"test-device\",\"host_ip\":\"10.0.0.1\",\"trigger\":\"Canh bao thu nghiem\",\"event_time\":\"$$2\",\"recovery_time\":\"$$3\",\"duration\":\"3s\"}"; echo; }; \
	t0=$$(date '+%Y.%m.%d %H:%M:%S'); send PROBLEM "$$t0" ""; sleep 3; send RESOLVED "$$t0" "$$(date '+%Y.%m.%d %H:%M:%S')"

test: test-startup ## Chạy toàn bộ test của gateway trên đúng Python của container
	docker run --rm -v "$(CURDIR):/repo:ro" -w /repo/alert-gateway -e PYTHONDONTWRITEBYTECODE=1 python:3.12-slim \
	  sh -c 'pip install -q --root-user-action=ignore -r requirements-dev.txt && python -m pytest -q -p no:cacheprovider'

test-startup:  ## Build image rồi khởi động thật với database trống và database cũ (thêm DB=đường/dẫn.db)
	python3 alert-gateway/tests/startup.py $(if $(DB),--db "$(DB)")

scenario:      ## make scenario S=device-down
	python3 scenarios/run.py $(S)

down:
	docker compose down

clean:         ## Xoá cả dữ liệu
	docker compose down -v
