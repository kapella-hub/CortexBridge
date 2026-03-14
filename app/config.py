"""Configuration for CortexBridge — loaded from environment variables."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    REDIS_URL: str = "redis://localhost:6379/3"
    MCP_HOST: str = "0.0.0.0"
    MCP_PORT: int = 8070
    NEXUS_API_URL: str = "http://localhost:8100"
    NEXUS_API_KEY: str = ""
    NEXUS_NAMESPACE: str = "cortexbridge"
    SESSION_TTL_DAYS: int = 7
    MAX_SESSIONS: int = 100
    DEFAULT_AGENT_ID: str = "default"

    # Component size limits
    PLAN_MAX_BYTES: int = 10240  # 10 KB
    DECISIONS_MAX: int = 50
    FILES_MAX: int = 100
    PROGRESS_MAX: int = 50
    SCRATCH_MAX: int = 50

    model_config = {"env_prefix": "CB_", "env_file": ".env", "extra": "ignore"}


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
