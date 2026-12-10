from __future__ import annotations

import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .config import get_settings
from .database import engine, init_db
from .routers import auth, habits, stats, sync

settings = get_settings()

# Lightweight per-IP sliding-window rate limiter for auth endpoints
_auth_hits: dict[str, deque[float]] = defaultdict(deque)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="To-Done — Offline-first visual habit tracker backend with JWT auth & cloud sync.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next) -> Response:
    # Rate-limit auth write routes in production (skip in tests)
    if (
        settings.environment != "test"
        and request.url.path.startswith("/api/v1/auth/")
        and request.method == "POST"
    ):
        client_ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
            request.client.host if request.client else "unknown"
        )
        now = time.monotonic()
        bucket = _auth_hits[client_ip]
        while bucket and now - bucket[0] > 60.0:
            bucket.popleft()
        if len(bucket) >= settings.auth_rate_limit_per_min:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many authentication attempts. Please wait a minute."},
            )
        bucket.append(now)

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


app.include_router(auth.router)
app.include_router(habits.router)
app.include_router(sync.router)
app.include_router(stats.router)


@app.get("/", tags=["health"])
def root() -> dict:
    return {
        "name": settings.app_name,
        "status": "ok",
        "version": "1.0.0",
        "docs": "/docs",
    }


@app.get("/health", tags=["health"])
def health() -> dict:
    # Verify DB connectivity so Render/Koyeb health checks catch DB issues early
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "healthy"}
