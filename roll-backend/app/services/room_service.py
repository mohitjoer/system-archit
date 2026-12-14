"""Room authorization and cross-pod WebSocket connection management."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import HTTPException, WebSocket
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.metrics import ws_active_connections
from app.models import Job

logger = logging.getLogger(__name__)
_WS_CHANNEL_PREFIX = "ws:room:"


async def require_room_access(
    room_id: str, user_id: str | None, db: AsyncSession
) -> dict[str, str]:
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
        self._pubsub_task: asyncio.Task[None] | None = None
        self._pubsub_client: Any = None

    async def start_pubsub(self) -> None:
        client = cache.create_pubsub_client()
        if client is None or self._pubsub_task is not None:
            return
        self._pubsub_client = client
        self._pubsub_task = asyncio.create_task(self._listen_pubsub())

    async def stop_pubsub(self) -> None:
        if self._pubsub_task is not None:
            self._pubsub_task.cancel()
            try:
                await self._pubsub_task
            except asyncio.CancelledError:
                pass
            self._pubsub_task = None
        if self._pubsub_client is not None:
            try:
                await self._pubsub_client.aclose()
            except Exception:
                pass
            self._pubsub_client = None

    async def _listen_pubsub(self) -> None:
        if self._pubsub_client is None:
            return
        pubsub = self._pubsub_client.pubsub()
        await pubsub.psubscribe(f"{_WS_CHANNEL_PREFIX}*")
        try:
            async for message in pubsub.listen():
                if message.get("type") != "pmessage":
                    continue
                channel = str(message.get("channel") or "")
                if not channel.startswith(_WS_CHANNEL_PREFIX):
                    continue
                room_id = channel[len(_WS_CHANNEL_PREFIX) :]
                if room_id not in self.rooms:
                    continue
                try:
                    payload = json.loads(message["data"])
                except Exception:
                    continue
                await self._deliver_local(room_id, payload)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Redis room pubsub listener stopped: %s", exc)
        finally:
            try:
                await pubsub.close()
            except Exception:
                pass

    async def connect(self, room_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.rooms.setdefault(room_id, set()).add(websocket)
        ws_active_connections.inc()

    def disconnect(self, room_id: str, websocket: WebSocket) -> None:
        connections = self.rooms.get(room_id)
        if connections is None:
            return
        if websocket in connections:
            connections.discard(websocket)
            ws_active_connections.dec()
        if not connections:
            self.rooms.pop(room_id, None)

    async def _deliver_local(self, room_id: str, payload: dict[str, Any]) -> None:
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

    async def broadcast(self, room_id: str, payload: dict[str, Any]) -> None:
        if cache.has_redis and self._pubsub_task is not None:
            published = await cache.publish(f"{_WS_CHANNEL_PREFIX}{room_id}", payload)
            if published:
                return
        await self._deliver_local(room_id, payload)


room_manager = RoomConnectionManager()
