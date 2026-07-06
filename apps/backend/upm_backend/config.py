"""Backend settings. All knobs come from the environment (Docker secrets / .env)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # NOTE: we intentionally do NOT auto-load a .env file here. The repo's `.env` is the
    # *Compose* env-file (it uses container hostnames like postgres:5432 / redis:6379) and
    # is injected as real env vars inside Docker. Local `uv run` processes read os.environ
    # only, so with no env set they fall back to safe local defaults (SQLite + dev mode).
    model_config = SettingsConfigDict(env_prefix="UPM_", extra="ignore")

    # Stores
    database_url: str = "sqlite+pysqlite:///./control.sqlite3"
    duckdb_path: str = "./data/duckdb/analytics.duckdb"
    duckdb_load_spatial: bool = False
    landing_dir: str = "./data/landing"
    export_dir: str = "./data/exports"
    upload_dir: str = "./data/uploads"
    backup_dir: str = "./data/backups"
    max_upload_mb: int = 200
    # Ops/retention (§12). Parquet landing files are the replay log; prune ones older than
    # this so the landing zone doesn't grow without bound. 0 disables pruning.
    landing_retention_days: int = 14

    # Redis: when unset, the backend runs in single-process "dev" mode
    # (in-memory cache, inline job runner, no Redis load-consumer thread).
    redis_url: str | None = None

    # Auth + credential encryption (connection registry, §4)
    secret_key: str | None = None  # Fernet key source for encrypting stored credentials
    jwt_secret: str = "dev-insecure-secret-change-me"
    jwt_alg: str = "HS256"
    access_ttl_min: int = 60
    refresh_ttl_days: int = 7

    @property
    def jwt_secret_is_insecure(self) -> bool:
        # Covers both known dev defaults (this file's and the Compose fallback), which
        # share the "dev-insecure" prefix by convention.
        return self.jwt_secret.startswith("dev-insecure")

    # Per-user token buckets on the expensive endpoints. 0 disables (same convention as
    # landing_retention_days). In-process by design: the backend is single-instance in
    # DuckDB mode; with N replicas (ClickHouse mode) the effective limit is N x this.
    rate_limit_query_per_min: int = 120
    rate_limit_ai_per_min: int = 20

    # Read path / freshness
    stale_k: float = 2.0
    query_cache_ttl_s: int = 300

    # Extraction source
    source_type: str = "synthetic"  # synthetic | oracle
    oracle_dsn: str | None = None
    oracle_user: str | None = None
    oracle_password: str | None = None
    allowed_source_schemas: str = "SON"

    # AI assistant. provider: anthropic | openai (OpenAI-compatible, e.g. on-prem Qwen) | none.
    llm_provider: str = "none"
    llm_base_url: str | None = None       # openai-compat base (…/v1) or override Anthropic base
    llm_api_key: str | None = None
    llm_model: str = "claude-sonnet-4-6"  # anthropic default; for Qwen set your model name
    llm_max_tokens: int = 1500
    llm_max_steps: int = 8                 # tool-calling loop cap (MCP loops need headroom)
    llm_sql_row_cap: int = 2000            # cap on rows the agent's SQL tool returns
    llm_max_retries: int = 2               # extra attempts on transient LLM failures
    llm_tool_result_max_chars: int = 8000  # cap on any tool result string fed to the model
    llm_prompt_cache: bool = True          # Anthropic: cache_control breakpoint on the system block
    # Compact mode: trims the tool set (7 core tools), shortens the system prompt, and tightens
    # the history/memory windows so a small local model (gemma-4B etc.) can drive the loop.
    # Auto-on for small OpenAI-compatible models; force with UPM_LLM_COMPACT=1.
    llm_compact: bool = False

    @property
    def compact_mode(self) -> bool:
        if self.llm_compact:
            return True
        m = (self.llm_model or "").lower()
        return self.llm_provider == "openai" and any(
            k in m for k in ("gemma", "phi", "1b", "2b", "3b", "4b")
        )
    # Sampling temperature, sent by the OpenAI-compatible provider only. Never sent to
    # Anthropic (newer Claude models reject sampling params).
    llm_temperature: float | None = None

    # MCP (Model Context Protocol) tool servers the assistant may consume. mcp_servers is a
    # JSON array of {"name", "transport": "http"|"stdio", "url", "auth_token", "command",
    # "args", "env", "enabled", "tool_deny": [...]}. Tools are namespaced mcp_<server>_<tool>
    # and gated behind the ai:mcp capability.
    mcp_enabled: bool = False
    mcp_servers: str = ""
    mcp_tool_timeout_s: int = 30

    # Analytics engine: duckdb (dev/local, single-writer file) | clickhouse (prod, scalable).
    analytics_engine: str = "duckdb"
    clickhouse_host: str = "clickhouse"
    clickhouse_port: int = 8123
    clickhouse_user: str = "upm"
    clickhouse_password: str | None = None
    clickhouse_database: str = "upm"
    clickhouse_secure: bool = False

    # Voice (Phase B) — local, OpenAI-compatible STT/TTS (e.g. `speaches`: faster-whisper +
    # Piper, fully offline). Empty => the frontend falls back to the browser Web Speech API.
    voice_base_url: str | None = None      # e.g. http://localhost:8000/v1
    voice_api_key: str | None = None
    stt_model: str = "Systran/faster-whisper-small"
    tts_model: str = "speaches-ai/piper-en_US-amy-low"
    tts_voice: str = "amy"

    @property
    def ai_enabled(self) -> bool:
        return self.llm_provider in ("anthropic", "openai") and bool(self.llm_api_key or self.llm_base_url)

    # Knowledge base: a Markdown / Obsidian vault the KG ingests (doc nodes with content,
    # tags, wikilinks) and the assistant can search + read. Also the target the ops journal
    # (auto-written briefings/incidents) writes back into. Empty => docs features are inert.
    docs_dir: str | None = None

    # Web
    cors_origins: str = "*"

    # Geospatial basemap (Phase 3). Empty => the frontend uses an offline dark-canvas
    # style (deck.gl points still render with zero map tiles). Point at a MapLibre style
    # URL (self-hosted TileServerGL for air-gapped, or hosted CARTO/MapLibre demotiles).
    basemap_style_url: str | None = None
    # Server-clamped row cap for the Explore map preview of an unsaved join.
    explore_preview_max_rows: int = 10000

    # Kepler.gl twin window (explore-only) — URL of a kepler.gl container to embed in an
    # iframe (run: docker run -p 8080:8080 -d krishnakhadka/keplergl:latest). Empty => the
    # Kepler tab shows setup instructions instead of an iframe.
    kepler_url: str | None = None

    @property
    def dev_mode(self) -> bool:
        return not self.redis_url

    @property
    def allowed_schemas_set(self) -> set[str]:
        return {s.strip() for s in self.allowed_source_schemas.split(",") if s.strip()}

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
