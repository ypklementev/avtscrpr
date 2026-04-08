from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # ── Database ────────────────────────────────────────────────────────────
    DATABASE_URL: str = (
        "postgresql+asyncpg://avito:avito@postgres:5432/avito"
    )

    # ── Redis ───────────────────────────────────────────────────────────────
    REDIS_URL: str = "redis://redis:6379/0"
    QUEUE_KEY: str = "avito:scrape_queue"
    PROCESSING_KEY: str = "avito:processing"   # hash: task_id → payload
    DAILY_SEEN_KEY: str = "avito:daily_seen"    # set of urls already processed today

    # ── Scraping behaviour ──────────────────────────────────────────────────
    RATE_LIMIT_SECONDS: float = 43.0            # 1 listing / 43 s
    MAX_RETRIES: int = 3
    BACKOFF_BASE: float = 2.0                   # exponential: 2^attempt seconds
    TASK_TIMEOUT_SECONDS: int = 60              # Playwright page timeout

    # ── Target ──────────────────────────────────────────────────────────────
    CATEGORY_URL: str = (
        "https://www.avito.ru/moskva/mototsikly_i_mototehnika/kvadrotsikly"
    )
    MAX_PAGES: int = 10                         # category pages to scan

    # ── Browser ─────────────────────────────────────────────────────────────
    HEADLESS: bool = True
    PROXY_URL: Optional[str] = None             # e.g. "http://user:pass@host:port"

    # ── App ─────────────────────────────────────────────────────────────────
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"


settings = Settings()
