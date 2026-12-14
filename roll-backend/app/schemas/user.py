from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PortfolioItem(BaseModel):
    title: str
    link: str
    description: str | None = None


class RegisterUserRequest(BaseModel):
    userId: str | None = None
    userImage: str | None = None
    firstName: str
    lastName: str | None = ""
    role: str
    bio: str | None = ""
    skills: list[str] | None = None
    experienceLevel: Literal["beginner", "intermediate", "expert"] | None = "beginner"
    portfolio: list[PortfolioItem] | None = None
    companyName: str | None = ""
    companyWebsite: str | None = ""


class EditUserRequest(BaseModel):
    bio: str | None = None
    firstName: str | None = None
    lastName: str | None = None
    skills: list[str] | None = None
    portfolio: list[PortfolioItem] | None = None
    experienceLevel: Literal["beginner", "intermediate", "expert"] | None = None
    companyName: str | None = None
    companyWebsite: str | None = None


class ReportUserRequest(BaseModel):
    reporterId: str | None = None
    reportedId: str
    reason: str
    jobId: str