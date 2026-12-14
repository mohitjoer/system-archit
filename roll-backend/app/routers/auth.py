"""Authentication routes (JWT + HTTP-only cookie)."""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import (
    create_access_token,
    get_optional_user,
    hash_password,
    verify_password,
)
from app.models.tables import AuthUser
from app.schemas.auth import SignInRequest

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignUpBody(BaseModel):
    name: str = Field(..., min_length=1)
    email: EmailStr
    password: str = Field(..., min_length=1)

    @field_validator("name")
    @classmethod
    def name_non_empty(cls, v: str) -> str:
        if not isinstance(v, str):
            raise ValueError("name must be a string")
        v2 = v.strip()
        if not v2:
            raise ValueError("name must be a non-empty string")
        return v2

    @field_validator("password")
    @classmethod
    def password_non_empty(cls, v: str) -> str:
        if not isinstance(v, str) or not v:
            raise ValueError("password must be a non-empty string")
        return v


def _user_payload(user: AuthUser) -> dict:
    return {
        "id": str(user.user_id),
        "email": user.email,
        "name": user.name,
        "image": user.image,
    }


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
        max_age=settings.access_token_expire_minutes * 60,
    )


@router.post("/sign-up", status_code=status.HTTP_201_CREATED)
async def sign_up(
    body: SignUpBody,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict:
    email = body.email.lower().strip()
    existing = await db.scalar(select(AuthUser).where(AuthUser.email == email))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = AuthUser(
        user_id=str(uuid4()),
        email=email,
        name=body.name.strip(),
        image=None,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(
        {
            "id": user.user_id,
            "email": user.email,
            "name": user.name,
            "image": user.image,
        }
    )
    _set_session_cookie(response, token)
    return {"user": _user_payload(user), "token": token}


@router.post("/sign-in")
async def sign_in(
    body: SignInRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict:
    email = body.email.lower().strip()
    user = await db.scalar(select(AuthUser).where(AuthUser.email == email))
    if not user or not verify_password(body.password, user.password_hash or ""):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(
        {
            "id": str(user.user_id),
            "email": user.email,
            "name": user.name,
            "image": user.image,
        }
    )
    _set_session_cookie(response, token)
    return {"user": _user_payload(user), "token": token}


@router.post("/sign-out")
async def sign_out(response: Response) -> dict:
    settings = get_settings()
    response.delete_cookie(key=settings.cookie_name, path="/")
    return {"success": True}


@router.get("/session")
async def session(user: dict | None = Depends(get_optional_user)) -> dict:
    if not user:
        return {"user": None}
    return {
        "user": {
            "id": str(user.get("id") or user.get("sub") or ""),
            "email": user.get("email"),
            "name": user.get("name"),
            "image": user.get("image"),
        }
    }
