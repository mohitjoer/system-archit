"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.db import close_db, init_db
from app.routers import auth, jobs, notifications, proposals, rooms, users

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await init_db()
    try:
        yield
    finally:
        await close_db()


app = FastAPI(title="FreelanceBase API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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


for api_router in (auth, users, jobs, proposals, notifications, rooms):
    app.include_router(api_router)
