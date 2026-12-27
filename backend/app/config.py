"""Application configuration loaded via pydantic-settings."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Typed environment configuration for Twiggy Genie."""

    DATABASE_URL: str = "sqlite+aiosqlite:///./twiggy.db"
    JWT_SECRET: str = "twiggy-genie-dev-secret-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 1440

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"

    FRONTEND_URL: str = "http://localhost:5173"
    SIMULATOR_STEP_SECONDS: float = 10.0
    SIMULATOR_CANCELLABLE_STEP_SECONDS: float = 15.0

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
