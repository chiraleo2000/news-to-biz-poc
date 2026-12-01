from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    POSTGRES_URL: str = ""
    REDIS_URL: str = "redis://redis:6379/0"

    MINIO_ENDPOINT: str = "minio:9000"
    MINIO_PUBLIC_URL: str = "http://localhost:9000"
    MINIO_ACCESS_KEY: str = ""
    MINIO_SECRET_KEY: str = ""
    MINIO_SECURE: bool = False

    NEO4J_URI: str = "bolt://neo4j:7687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = ""

    EMBED_PROVIDER: str = "local"  # local | tei
    EMBED_TEI_URL: str = "http://embed:8080"
    LLM_PROVIDER: str = "mock"  # mock | anthropic | gemini
    LLM_PRIMARY_MODEL: str = "claude-sonnet-4-5"
    LLM_FAST_MODEL: str = "claude-haiku-4-5"

    JWT_SECRET: str = ""
    JWT_TTL_MINUTES: int = 720
    DEMO_AUTH_ENABLED: bool = True
    DEMO_ADMIN_PASSWORD: str = ""
    DEMO_USER_PASSWORD: str = ""
    DEMO_VIEWER_PASSWORD: str = ""
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000,http://console"

    MAX_UPLOAD_MB: int = 50
    MAX_DOC_TEXT_KB: int = 200
    API_INTERNAL_URL: str = "http://api:8000"
    VAULT_DIR: str = "/vault"
    CONSOLE_DEFAULT_ACTOR: str = "admin01"
    FETCH_PROVIDER: str = "http_bs4"
    SEARCH_PROVIDER: str = "searxng"
    SEARXNG_URL: str = ""
    CRAWL4AI_URL: str = ""
    FETCH_RESPECT_ROBOTS: bool = True
    FETCH_TIMEOUT_SEC: float = 20.0
    FETCH_MAX_BYTES: int = 2_000_000
    FETCH_MIN_INTERVAL_SEC: float = 0.4
    COLLECTOR_SERVICE_TOKEN: str = "n2b_collector_internal"


@lru_cache
def get_settings() -> Settings:
    return Settings()
