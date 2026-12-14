from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import get_current_user_id
from app.models.tables import Notification
from app.schemas.notification import NotificationPatchRequest

router = APIRouter()


@router.get("/api/notifications")
async def get_notifications(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user_id = get_current_user_id(request)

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
        return {"success": True, "message": "Notification marked as read"}

    # Should not be reachable due to Literal validation, but keep safe
    raise HTTPException(status_code=400, detail="Invalid action")
