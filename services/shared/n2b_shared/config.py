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

    EMBED_PROVIDER: str = "local"  # local | lmstudio | tei | bedrock (lmstudio falls back to local when unreachable)
    EMBED_TEI_URL: str = "http://embed:8080"
    BEDROCK_EMBED_MODEL_ID: str = "cohere.embed-multilingual-v3"
    BEDROCK_FAST_MODEL_ID: str = "global.anthropic.claude-haiku-4-5-20251001-v1:0"
    # Step 2 / Step 6 tunables
    SIMHASH_NEAR_DUP_BITS: int = 2
    REWRITE_COSINE_THRESHOLD: float = 0.93
    EVENT_MERGE_COSINE: float = 0.86
    LINE_CHANNEL_SECRET: str = ""
    LLM_PROVIDER: str = "mock"  # mock | lmstudio | bedrock (.env.example / compose default to lmstudio)
    # LM Studio = OpenAI-compatible local server. From a container use http://host.docker.internal:1234/v1.
    LMSTUDIO_BASE_URL: str = "http://localhost:1234/v1"
    LMSTUDIO_API_KEY: str = "lm-studio"  # LM Studio accepts any string
    LMSTUDIO_MODEL: str = ""  # chat model id; empty = first loaded non-embedding model
    LMSTUDIO_FAST_MODEL: str = ""  # optional lighter model for tagging / rerank; empty = LMSTUDIO_MODEL
    LMSTUDIO_EMBED_MODEL: str = ""  # embedding model id; empty = first loaded embedding model
    LMSTUDIO_EMBED_QUERY_PREFIX: str = ""  # empty = automatic for nomic / embeddinggemma
    LMSTUDIO_EMBED_DOC_PREFIX: str = ""
    LMSTUDIO_TIMEOUT: int = 180  # seconds to wait for one completion (local inference can be slow)
    LLM_PRIMARY_MODEL: str = "claude-sonnet-4-5"
    LLM_FAST_MODEL: str = "claude-haiku-4-5"
    AWS_BEARER_TOKEN_BEDROCK: str = ""
    AWS_ACCESS_KEY_ID: str = ""
    AWS_SECRET_ACCESS_KEY: str = ""
    BEDROCK_REGION: str = "us-east-1"
    BEDROCK_MODEL_ID: str = "global.anthropic.claude-sonnet-4-5-20250929-v1:0"
    BEDROCK_MAX_TOKENS: int = 4096
    CLOUD_LLM_TIMEOUT: int = 180

    JWT_SECRET: str = ""
    # Development only: trust X-N2B-Actor / X-N2B-Role headers without a login. Never enable on a shared machine.
    ALLOW_HEADER_AUTH: bool = False
    # Seconds a search waits for the AI to reorder results before showing them in plain order (0 = no limit)
    SEARCH_RERANK_TIMEOUT: float = 20.0
    JWT_TTL_MINUTES: int = 720
    DEMO_AUTH_ENABLED: bool = True
    DEMO_ADMIN_PASSWORD: str = ""
    DEMO_USER_PASSWORD: str = ""
    DEMO_VIEWER_PASSWORD: str = ""
    DEMO_REVIEWER_PASSWORD: str = ""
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
    FETCH_ALLOW_PRIVATE: bool = False  # SSRF guard: allow fetching private/loopback hosts (dev only)
    FETCH_TIMEOUT_SEC: float = 20.0
    FETCH_MAX_BYTES: int = 2_000_000
    FETCH_MIN_INTERVAL_SEC: float = 0.4
    # Dev default only; override via .env in real deployments.
    COLLECTOR_SERVICE_TOKEN: str = "n2b_collector_internal"  # noqa: S105

    # Sibling all-news kits (AI / Gov / Police / Tech-Law)
    SIBLING_ROOT: str = "/siblings"
    # News desk (role-based console)
    DESK_FILES_DIR: str = "/data/desk"  # files people upload through the console
    DESK_AUTO_IMPORT_HOURS: float = 6.0  # 0 = no automatic import

    # Part 2.6 read-only n2b-mcp gateway
    MCP_DATA_PUBLIC_URL: str = "https://ai-pc-dev-poc.ngrok-free.app/mcp"
    MCP_RATE_LIMIT_PER_MIN: int = 60
    MCP_CACHE_TTL_SEC: int = 600
    MCP_MAX_RESPONSE_BYTES: int = 102400
    SIBLING_MCP_HOST: str = "host.docker.internal"
    SIBLING_GATEWAY_URL: str = "http://host.docker.internal:8790"
    SIBLING_MCP_AI_URL: str = ""
    SIBLING_MCP_GOV_URL: str = ""
    SIBLING_MCP_POLICE_URL: str = ""
    SIBLING_MCP_TECHLAW_URL: str = ""
    SIBLING_IMPORT_POST_LIMIT: int = 8
    COLLECTOR_RSS_LIMIT: int = 20  # items taken from one RSS feed per collector run (plan 11.1: first run = 20)
    SIBLING_IMPORT_PDF_LIMIT: int = 3


@lru_cache
def get_settings() -> Settings:
    return Settings()
