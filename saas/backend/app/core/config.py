from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Toàn bộ cấu hình đọc từ biến môi trường tiền tố NG_ (12-factor)."""

    model_config = SettingsConfigDict(env_prefix="NG_", env_file=".env", extra="ignore")

    env: str = "dev"  # dev | prod
    database_url: str = "postgresql+asyncpg://netguard:netguard@localhost:5432/netguard"
    db_pool_size: int = 10

    jwt_secret: str = "dev-only-change-me"
    jwt_ttl_minutes: int = 60

    cors_origins: list[str] = []

    # Worker
    worker_batch: int = 200          # số thiết bị tối đa mỗi lần claim
    worker_concurrency: int = 100    # số probe chạy song song trong một worker
    worker_idle_sleep_s: float = 1.0
    notifier_max_attempts: int = 6
    # Chặn SSRF: không cho probe/webhook trỏ vào IP nội bộ (bật lại trong lab/on-prem)
    allow_private_targets: bool = False

    @model_validator(mode="after")
    def _prod_guard(self) -> "Settings":
        if self.env == "prod" and (self.jwt_secret.startswith("dev-") or len(self.jwt_secret) < 32):
            raise ValueError("NG_JWT_SECRET phải được đặt (>= 32 ký tự) khi NG_ENV=prod")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
