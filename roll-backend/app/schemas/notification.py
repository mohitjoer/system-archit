from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class NotificationPatchRequest(BaseModel):
    action: Literal["markAllRead", "markRead"]
    notificationId: str | None = None