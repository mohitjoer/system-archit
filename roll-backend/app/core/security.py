"""Password, session JWT, and room token helpers."""

from datetime import datetime, timedelta, timezone
from typing import TypedDict

import bcrypt
import jwt
from fastapi import HTTPException, Request

from app.core.config import get_settings


class SessionUser(TypedDict):
    id: str
    email: str
    name: str
    image: str | None


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(user: dict) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    claims = {
        **user,
        "sub": str(user.get("id") or user.get("_id") or user.get("sub") or ""),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "type": "access",
    }
    return jwt.encode(claims, settings.effective_jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict | None:
    settings = get_settings()
    try:
        claims = jwt.decode(token, settings.effective_jwt_secret, algorithms=[settings.jwt_algorithm])
        if claims.get("type") != "access":
            return None
        user_id = claims.get("id") or claims.get("sub")
        if not user_id:
            return None
        claims.setdefault("id", str(user_id))
        return claims
    except (jwt.PyJWTError, ValueError, TypeError):
        return None


def extract_token_from_request(request: Request) -> str | None:
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return token.strip()
    return request.cookies.get(get_settings().cookie_name)


def get_optional_user(request: Request) -> dict | None:
    token = extract_token_from_request(request)
    return decode_access_token(token) if token else None


def get_current_user(request: Request) -> dict:
    user = get_optional_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return user


def get_current_user_id(request: Request) -> str:
    user = get_current_user(request)
    return str(user.get("id") or user.get("sub"))


def issue_room_token(user_id: str, role: str, room_id: str) -> str:
    if role not in ("client", "freelancer"):
        raise ValueError("role must be 'client' or 'freelancer'")
    settings = get_settings()
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "userId": user_id,
            "role": role,
            "roomId": room_id,
            "iat": now,
            "exp": now + timedelta(seconds=settings.room_token_ttl_seconds),
            "type": "room",
        },
        settings.effective_jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def verify_room_token(token: str | None) -> dict | None:
    if not token:
        return None
    settings = get_settings()
    try:
        claims = jwt.decode(token, settings.effective_jwt_secret, algorithms=[settings.jwt_algorithm])
        if (
            claims.get("type") != "room"
            or claims.get("role") not in ("client", "freelancer")
            or not claims.get("userId")
            or not claims.get("roomId")
        ):
            return None
        return {key: claims[key] for key in ("userId", "role", "roomId", "exp")}
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        return None

