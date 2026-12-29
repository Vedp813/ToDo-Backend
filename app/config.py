from __future__ import annotations

import os
from functools import lru_cache
from dotenv import load_dotenv

load_dotenv()

DEFAULT_ALLOWED_ORIGINS = (
    "https://todone.app,https://www.todone.app,http://localhost:3000,http://localhost:5173"
)


class Settings:
    def __init__(self, environment_override: str | None = None) -> None:
        self.app_name: str = os.getenv("APP_NAME", "To-Done API")
        self.environment: str = environment_override or os.getenv("ENVIRONMENT", "development")
        self.database_url: str = self._normalize_database_url(
            os.getenv("DATABASE_URL", "sqlite:///./discipline.db")
        )
        self.jwt_secret: str = os.getenv(
            "JWT_SECRET", "dev-insecure-secret-change-me-in-production"
        )
        self.jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256")
        self.access_token_expire_minutes: int = int(
            os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "10080")  # 7 days
        )
        self.refresh_token_expire_days: int = int(
            os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "30")
        )
        # Never allow wildcard '*' reflection — strictly allow explicit origins only.
        cors_raw = os.getenv("CORS_ORIGINS", DEFAULT_ALLOWED_ORIGINS)
        parsed_origins = [
            o.strip() for o in cors_raw.split(",") if o.strip() and o.strip() != "*"
        ]
        self.cors_origins: list[str] = parsed_origins or ["https://todone.app"]

        self.firebase_project_id: str = os.getenv("FIREBASE_PROJECT_ID", "").strip()
        self.redis_url: str = os.getenv("REDIS_URL", "").strip()
        self.auth_rate_limit_per_min: int = int(
            os.getenv("AUTH_RATE_LIMIT_PER_MIN", "30")
        )
        self.sync_rate_limit_per_min: int = int(
            os.getenv("SYNC_RATE_LIMIT_PER_MIN", "120")
        )
        self.sync_page_limit: int = int(os.getenv("SYNC_PAGE_LIMIT", "500"))

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in ("production", "prod")

    @staticmethod
    def _normalize_database_url(url: str) -> str:
        """Normalize Postgres URLs (Render/Neon/Supabase/Railway) for SQLAlchemy + psycopg3."""
        cleaned = url.strip()
        if cleaned.startswith("postgres://"):
            return "postgresql+psycopg://" + cleaned[len("postgres://") :]
        if cleaned.startswith("postgresql://") and "+psycopg" not in cleaned:
            return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
        return cleaned


@lru_cache
def get_settings() -> Settings:
    return Settings()
