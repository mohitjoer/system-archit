"""Room authorization and WebSocket connection management."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, WebSocket
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job


async def require_room_access(room_id: str, user_id: str | None, db: AsyncSession) -> dict[str, str]:
    if not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    result = await db.execute(select(Job).where(Job.job_id == room_id))
    job = result.scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail="Room not found")

    if job.client_id == user_id:
        return {"userId": user_id, "role": "client", "roomId": room_id}
    if job.freelancer_id and job.freelancer_id == user_id:
        return {"userId": user_id, "role": "freelancer", "roomId": room_id}

    raise HTTPException(status_code=403, detail="Forbidden: not a participant")


class RoomConnectionManager:
    def __init__(self) -> None:
        self.rooms: dict[str, set[WebSocket]] = {}

    async def connect(self, room_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.rooms.setdefault(room_id, set()).add(websocket)

    def disconnect(self, room_id: str, websocket: WebSocket) -> None:
        connections = self.rooms.get(room_id)
        if connections is None:
            return
        connections.discard(websocket)
        if not connections:
            self.rooms.pop(room_id, None)

    async def broadcast(self, room_id: str, payload: dict[str, Any]) -> None:
        connections = self.rooms.get(room_id)
        if not connections:
            return
        dead: list[WebSocket] = []
        for websocket in tuple(connections):
            try:
                await websocket.send_json(payload)
            except Exception:
                dead.append(websocket)
        for websocket in dead:
            self.disconnect(room_id, websocket)


room_manager = RoomConnectionManager()
