from __future__ import annotations

from pydantic import BaseModel


class RoomMessageCreateRequest(BaseModel):
    message: str