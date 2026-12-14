from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core import db as app_db
from app.core.db import get_db, get_read_db
from app.core.security import get_current_user_id
from app.models.tables import Notification
from app.schemas.notification import NotificationPatchRequest

router = APIRouter()


async def _fetch_notifications_payload(db: AsyncSession, user_id: str) -> dict:
    settings = get_settings()

    async def _load() -> dict:
        result = await db.scalars(
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc())
            .limit(50)
        )
        items = list(result.all())

        unread_count = await db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == user_id, Notification.read.is_(False))
        )

        return {
            "success": True,
            "data": [n.to_api_dict() for n in items],
            "unreadCount": int(unread_count or 0),
        }

    return await cache.coalesce(
        f"notif:{user_id}", _load, settings.cache_ttl_notifications_seconds
    )


@router.get("/api/notifications")
async def get_notifications(
    request: Request,
    db: AsyncSession = Depends(get_read_db),
):
    user_id = get_current_user_id(request)
    return await _fetch_notifications_payload(db, user_id)


@router.get("/api/notifications/stream")
async def stream_notifications(request: Request):
    """Server-Sent Events stream pushing notification snapshots in real time."""
    user_id = get_current_user_id(request)

    async def event_generator():
        async with cache.subscribe_notifications(user_id) as queue:
            async with app_db.read_session_maker() as db:
                initial = await _fetch_notifications_payload(db, user_id)
            yield f"event: notifications\ndata: {json.dumps(initial)}\n\n"

            while True:
                if await request.is_disconnected():
                    break
                try:
                    await asyncio.wait_for(queue.get(), timeout=25.0)
                    async with app_db.read_session_maker() as db:
                        latest = await _fetch_notifications_payload(db, user_id)
                    yield f"event: notifications\ndata: {json.dumps(latest)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.patch("/api/notifications")
async def patch_notifications(
    payload: NotificationPatchRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user_id = get_current_user_id(request)

    if payload.action == "markAllRead":
        await db.execute(
            update(Notification)
            .where(Notification.user_id == user_id, Notification.read.is_(False))
            .values(read=True)
        )
        await db.commit()
        await cache.delete(f"notif:{user_id}")
        await cache.publish_notification(user_id)
        return {"success": True, "message": "All notifications marked as read"}

    if payload.action == "markRead":
        if not payload.notificationId:
            raise HTTPException(status_code=400, detail="notificationId is required")
        result = await db.scalars(
            select(Notification).where(
                Notification.notification_id == payload.notificationId,
                Notification.user_id == user_id,
            )
        )
        notification = result.first()
        if notification:
            notification.read = True
            await db.commit()
            await cache.delete(f"notif:{user_id}")
            await cache.publish_notification(user_id)
        return {"success": True, "message": "Notification marked as read"}

    raise HTTPException(status_code=400, detail="Invalid action")
