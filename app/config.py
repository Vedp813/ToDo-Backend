from __future__ import annotations

import os
from functools import lru_cache
from dotenv import load_dotenv

load_dotenv()


class Settings:
    def __init__(self) -> None:
        self.app_name: str = os.getenv("APP_NAME", "To-Done API")
        self.environment: str = os.getenv("ENVIRONMENT", "development")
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
        cors_raw = os.getenv("CORS_ORIGINS", "*")
        self.cors_origins: list[str] = [
            o.strip() for o in cors_raw.split(",") if o.strip()
        ]
        self.firebase_project_id: str = os.getenv("FIREBASE_PROJECT_ID", "").strip()
        # Basic in-memory auth rate limit (requests per IP per minute)
        self.auth_rate_limit_per_min: int = int(
            os.getenv("AUTH_RATE_LIMIT_PER_MIN", "30")
        )

    @staticmethod
    def _normalize_database_url(url: str) -> str:
        """Normalize free-tier Postgres URLs (Render/Neon/Supabase/Railway) for SQLAlchemy + psycopg3."""
        cleaned = url.strip()
        if cleaned.startswith("postgres://"):
            return "postgresql+psycopg://" + cleaned[len("postgres://") :]
        if cleaned.startswith("postgresql://") and "+psycopg" not in cleaned:
            return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
        return cleaned


@lru_cache
def get_settings() -> Settings:
    return Settings()
