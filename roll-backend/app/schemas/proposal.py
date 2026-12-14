from __future__ import annotations

from pydantic import BaseModel


class ProposalCreateRequest(BaseModel):
    jobId: str
    message: str
    proposedAmount: float
    estimatedDays: int


class ProposalUpdateRequest(BaseModel):
    message: str
    proposedAmount: float
    estimatedDays: int