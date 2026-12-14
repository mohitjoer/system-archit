from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class JobCreateRequest(BaseModel):
    title: str
    description: str
    category: str
    budget: float
    budgetType: Literal["fixed", "hourly"] = "fixed"
    budgetMax: float | None = None
    deadline: str | datetime
    references: list[str] = Field(default_factory=list)
    resources: list[str] = Field(default_factory=list)


class JobEditRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    category: str | None = None
    budget: float | None = None
    budgetType: Literal["fixed", "hourly"] | None = None
    budgetMax: float | None = None
    deadline: str | datetime | None = None
    references: list[str] | None = None
    resources: list[str] | None = None


class ConfirmCompletionRequest(BaseModel):
    role: Literal["client", "freelancer"]