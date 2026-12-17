"""Application settings, read from environment variables.

In development a `.env` file in the project root is loaded automatically
(if python-dotenv is installed). Real environment variables always win.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

try:  # python-dotenv is optional at runtime
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

DEV_SECRET = "dev-insecure-secret-change-me"

DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-5-5",
}


def _str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"Environment variable {name} must be an integer, got {raw!r}") from exc


def _list(name: str) -> list[str]:
    return [item.strip() for item in _str(name).split(",") if item.strip()]


def _normalize_database_url(url: str) -> str:
    # Some hosts still hand out the legacy "postgres://" scheme.
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


@dataclass(frozen=True)
class Settings:
    environment: str
    database_url: str
    secret_key: str
    access_token_expire_minutes: int
    llm_provider: str  # auto | openai | anthropic | extractive
    llm_model: str
    openai_api_key: str
    anthropic_api_key: str
    max_upload_mb: int
    max_pages: int
    chunk_chars: int
    max_chunks: int
    cors_origins: list[str]
    rate_limit_auth: int  # requests per minute per IP, 0 disables
    rate_limit_upload: int
    log_level: str
    log_json: bool
    rate_limit_chat: int = 30  # chat and flashcard requests per minute per IP

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def resolved_provider(self) -> str:
        """The summarization engine that will actually be used."""
        provider = self.llm_provider
        if provider == "auto":
            if self.anthropic_api_key:
                return "anthropic"
            if self.openai_api_key:
                return "openai"
            return "extractive"
        if provider == "anthropic" and not self.anthropic_api_key:
            return "extractive"
        if provider == "openai" and not self.openai_api_key:
            return "extractive"
        return provider

    def model_for(self, provider: str) -> str:
        return self.llm_model or DEFAULT_MODELS.get(provider, "")


@lru_cache
def get_settings() -> Settings:
    environment = _str("ENVIRONMENT", "development").lower()
    provider = _str("LLM_PROVIDER", "auto").lower()
    if provider not in {"auto", "openai", "anthropic", "extractive"}:
        raise RuntimeError("LLM_PROVIDER must be one of: auto, openai, anthropic, extractive")

    settings = Settings(
        environment=environment,
        database_url=_normalize_database_url(_str("DATABASE_URL", "sqlite:///./data/app.db")),
        secret_key=_str("SECRET_KEY", DEV_SECRET),
        access_token_expire_minutes=_int("ACCESS_TOKEN_EXPIRE_MINUTES", 60),
        llm_provider=provider,
        llm_model=_str("LLM_MODEL"),
        openai_api_key=_str("OPENAI_API_KEY"),
        anthropic_api_key=_str("ANTHROPIC_API_KEY"),
        max_upload_mb=_int("MAX_UPLOAD_MB", 15),
        max_pages=_int("MAX_PAGES", 200),
        chunk_chars=_int("CHUNK_CHARS", 12000),
        max_chunks=_int("MAX_CHUNKS", 12),
        cors_origins=_list("CORS_ORIGINS"),
        rate_limit_auth=_int("RATE_LIMIT_AUTH", 10),
        rate_limit_upload=_int("RATE_LIMIT_UPLOAD", 10),
        log_level=_str("LOG_LEVEL", "INFO").upper(),
        log_json=_str("LOG_JSON", "true" if environment == "production" else "false").lower() == "true",
        rate_limit_chat=_int("RATE_LIMIT_CHAT", 30),
    )

    if settings.is_production and (settings.secret_key == DEV_SECRET or len(settings.secret_key) < 32):
        raise RuntimeError(
            "SECRET_KEY must be set to a random string of at least 32 characters in production. "
            'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    return settings
