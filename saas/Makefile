.PHONY: up down logs test dev-api dev-worker dev-web migrate

up:            ## Chạy toàn bộ hệ thống bằng Docker
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api worker

test:          ## Test backend (cần Postgres; xem NG_TEST_DATABASE_URL)
	cd backend && pytest -q

# --- Phát triển không cần Docker (Postgres local) ---
migrate:
	cd backend && alembic upgrade head

dev-api:
	cd backend && NG_ALLOW_PRIVATE_TARGETS=true uvicorn app.main:app --reload --port 8000

dev-worker:
	cd backend && NG_ALLOW_PRIVATE_TARGETS=true python -m app.worker

dev-web:
	cd frontend && npm run dev
