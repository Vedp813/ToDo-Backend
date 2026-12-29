from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .config import Settings, get_settings
from .database import engine, init_db
from .routers import auth, habits, stats, sync


class SlidingWindowRateLimiter:
    """
    Redis-backed sliding-window rate limiter (when REDIS_URL is configured and
    redis-py is installed) with a thread-safe in-memory fallback.
    """

    def __init__(self, redis_url: str = "") -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._redis = None
        if redis_url:
            try:
                import redis  # type: ignore

                self._redis = redis.Redis.from_url(
                    redis_url, decode_responses=True, socket_connect_timeout=1.5
                )
            except Exception:
                self._redis = None

    def allow(self, key: str, limit_per_minute: int) -> bool:
        if self._redis is not None:
            try:
                window_slot = int(time.time() // 60)
                rkey = f"todone:rl:{key}:{window_slot}"
                count = self._redis.incr(rkey)
                if count == 1:
                    self._redis.expire(rkey, 65)
                return int(count) <= limit_per_minute
            except Exception:
                pass

        now = time.monotonic()
        with self._lock:
            bucket = self._buckets[key]
            while bucket and now - bucket[0] > 60.0:
                bucket.popleft()
            if len(bucket) >= limit_per_minute:
                return False
            bucket.append(now)
            return True


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    active_settings = custom_settings or get_settings()
    is_prod = active_settings.is_production
    rate_limiter = SlidingWindowRateLimiter(active_settings.redis_url)

    application = FastAPI(
        title=active_settings.app_name,
        version="2.0.0",
        description="To-Done v2.0 — Offline-first visual habit tracker backend with HLC delta sync.",
        lifespan=lifespan,
        # Lock down OpenAPI / Swagger UI in production
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )

    # Strict CORS: explicit origin allowlist, never wildcard reflection with credentials
    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @application.middleware("http")
    async def security_and_rate_limit_middleware(
        request: Request, call_next
    ) -> Response:
        if active_settings.environment != "test" and request.method in ("POST", "DELETE"):
            client_ip = (
                request.headers.get("x-forwarded-for", "").split(",")[0].strip()
                or (request.client.host if request.client else "unknown")
            )
            path = request.url.path
            if path.startswith("/api/v1/auth/"):
                if not rate_limiter.allow(
                    f"auth:{client_ip}", active_settings.auth_rate_limit_per_min
                ):
                    return JSONResponse(
                        status_code=429,
                        content={
                            "detail": "Too many authentication attempts. Please wait a minute."
                        },
                    )
            elif path.startswith("/api/v1/sync"):
                if not rate_limiter.allow(
                    f"sync:{client_ip}", active_settings.sync_rate_limit_per_min
                ):
                    return JSONResponse(
                        status_code=429,
                        content={
                            "detail": "Sync rate limit exceeded. Please retry shortly."
                        },
                    )

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    application.include_router(auth.router)
    application.include_router(habits.router)
    application.include_router(sync.router)
    application.include_router(stats.router)

    @application.get("/", tags=["health"])
    def root() -> dict:
        meta = {
            "name": active_settings.app_name,
            "status": "ok",
            "version": "2.0.0",
        }
        if not is_prod:
            meta["docs"] = "/docs"
        return meta

    @application.get("/health", tags=["health"])
    @application.get("/api/v1/health", tags=["health"])
    def health() -> dict:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "healthy"}

    return application


app = create_app()
