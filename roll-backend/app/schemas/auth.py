from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field, field_validator


class SignUpRequest(BaseModel):
    name: str = Field(..., min_length=1)

    @field_validator("name")
    @classmethod
    def name_non_empty(cls, v: str) -> str:
        if not isinstance(v, str):
            raise ValueError("name must be a string")
        v2 = v.strip()
        if not v2:
            raise ValueError("name must be a non-empty string")
        return v2


class SignInRequest(BaseModel):
    email: EmailStr
    password: str


class AuthUserResponse(BaseModel):
    id: str
    email: str
    name: str
    image: str | None = None


class AuthResponse(BaseModel):
    user: AuthUserResponse
    token: str


class SessionResponse(BaseModel):
    user: AuthUserResponse | None = None