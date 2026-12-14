"""Application API routers."""

from importlib import import_module

from fastapi import APIRouter


def _load_router(module_name: str) -> APIRouter:
    """Load a router module, allowing independently added API groups to be absent."""
    try:
        module = import_module(f".{module_name}", __name__)
    except ModuleNotFoundError as exc:
        if exc.name != f"{__name__}.{module_name}":
            raise
        return APIRouter()
    return module.router


auth = _load_router("auth")
users = _load_router("users")
jobs = _load_router("jobs")
proposals = _load_router("proposals")
notifications = _load_router("notifications")
rooms = _load_router("rooms")

__all__ = ["auth", "users", "jobs", "proposals", "notifications", "rooms"]
