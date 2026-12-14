"""FastAPI application entry point."""

from contextlib import asynccontextmanager
import time
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import close_db, init_db
from app.core.metrics import (
    http_request_duration_seconds,
    http_requests_total,
    render_metrics,
)
from app.routers import auth, jobs, notifications, proposals, rooms, users
from app.services.room_service import room_manager

settings = get_settings()

_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_NO_STORE_PREFIXES = (
    "/api/auth/",
    "/api/room/",
    "/api/user/me",
    "/api/user/export",
    "/api/notifications",
    "/api/dashboard",
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await init_db()
    await cache.init()
    await room_manager.start_pubsub()
    try:
        yield
    finally:
        await room_manager.stop_pubsub()
        await cache.close()
        await close_db()


app = FastAPI(title="FreelanceBase API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_and_csrf_middleware(request: Request, call_next):
    # Enforce Origin check on cookie-authenticated state-changing requests (CSRF defense).
    if request.method in _STATE_CHANGING_METHODS:
        origin = request.headers.get("origin")
        has_cookie = settings.cookie_name in request.cookies
        has_bearer = request.headers.get("authorization", "").lower().startswith("bearer ")
        if origin and has_cookie and not has_bearer:
            allowed = set(settings.cors_origins)
            if origin not in allowed:
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": "Forbidden: untrusted origin",
                        "message": "Forbidden: untrusted origin",
                        "error": "Forbidden: untrusted origin",
                        "success": False,
                    },
                )

    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    if request.url.path != "/metrics":
        route = request.scope.get("route")
        route_path = getattr(route, "path", None) or "unmatched"
        http_requests_total.labels(
            method=request.method,
            path=route_path,
            status=str(response.status_code),
        ).inc()
        http_request_duration_seconds.labels(
            method=request.method,
            path=route_path,
        ).observe(elapsed)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    if request.url.path.startswith(_NO_STORE_PREFIXES):
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["Pragma"] = "no-cache"
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict):
        content = dict(exc.detail)
        message = (
            content.get("message")
            or content.get("error")
            or content.get("detail")
            or str(exc.detail)
        )
        content.setdefault("detail", exc.detail)
        content["message"] = str(message)
        content["error"] = str(content.get("error") or message)
        content["success"] = False
    else:
        message = str(exc.detail)
        content = {
            "detail": exc.detail,
            "message": message,
            "error": message,
            "success": False,
        }
    return JSONResponse(
        status_code=exc.status_code,
        content=content,
        headers=exc.headers,
    )


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    payload, content_type = render_metrics()
    return Response(content=payload, media_type=content_type)


for api_router in (auth, users, jobs, proposals, notifications, rooms):
    app.include_router(api_router)
