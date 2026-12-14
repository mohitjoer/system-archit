"""REST and native WebSocket endpoints for chat rooms."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db, get_session_maker
from app.core.encryption import encrypt_field
from app.core.security import (
    get_current_user_id,
    issue_room_token,
    verify_room_token,
)
from app.models import Room, RoomMessage
from app.schemas.room import RoomMessageCreateRequest
from app.services.room_service import require_room_access, room_manager

router = APIRouter(tags=["rooms"])


async def _ensure_room(db: AsyncSession, room_id: str) -> None:
    room = await db.get(Room, room_id)
    if room is None:
        db.add(Room(room_id=room_id))
        await db.commit()


async def _get_room_messages(db: AsyncSession, room_id: str) -> list[RoomMessage]:
    result = await db.execute(
        select(RoomMessage)
        .where(RoomMessage.room_id == room_id)
        .order_by(RoomMessage.timestamp.asc())
    )
    return list(result.scalars().all())


@router.get("/api/room/{room_id}")
async def get_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_room_access(room_id, user_id, db)
    await _ensure_room(db, room_id)
    messages = await _get_room_messages(db, room_id)
    return {
        "roomId": room_id,
        "messages": [message.to_api_dict() for message in messages],
    }


@router.post("/api/room/{room_id}")
@router.post("/api/room/{room_id}/message")
async def create_room_message(
    room_id: str,
    body: RoomMessageCreateRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> dict:
    access = await require_room_access(room_id, user_id, db)
    text = body.message.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    await _ensure_room(db, room_id)
    message = RoomMessage(
        id=str(uuid4()),
        room_id=room_id,
        sender_id=access["userId"],
        role=access["role"],
        message=encrypt_field(text, aad=f"room:{room_id}"),
        timestamp=datetime.now(timezone.utc),
    )
    db.add(message)
    await db.commit()

    messages = await _get_room_messages(db, room_id)
    return {
        "success": True,
        "room": {
            "roomId": room_id,
            "messages": [item.to_api_dict() for item in messages],
        },
    }


@router.get("/api/room/{room_id}/socket-token")
async def get_room_socket_token(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    access = await require_room_access(room_id, user_id, db)
    return {"token": issue_room_token(access["userId"], access["role"], room_id)}


@router.websocket("/ws/room/{room_id}")
async def room_websocket(websocket: WebSocket, room_id: str) -> None:
    token = websocket.query_params.get("token")
    claims = verify_room_token(token)
    if not claims or claims["roomId"] != room_id:
        await websocket.close(code=4401, reason="unauthorized")
        return

    await room_manager.connect(room_id, websocket)
    try:
        await websocket.send_json({"type": "roomJoined", "roomId": room_id})
        while True:
            payload = await websocket.receive_json()
            if not isinstance(payload, dict):
                continue
            if payload.get("type") not in (None, "chatMessage"):
                continue

            raw_message = payload.get("message")
            if not isinstance(raw_message, str):
                continue
            text = raw_message.strip()
            if not text:
                continue

            timestamp = datetime.now(timezone.utc)
            message = RoomMessage(
                id=str(uuid4()),
                room_id=room_id,
                sender_id=claims["userId"],
                role=claims["role"],
                message=encrypt_field(text, aad=f"room:{room_id}"),
                timestamp=timestamp,
            )
            session_maker = get_session_maker()
            async with session_maker() as db:
                await _ensure_room(db, room_id)
                db.add(message)
                await db.commit()

            await room_manager.broadcast(
                room_id,
                {
                    "type": "chatMessage",
                    "_id": message.id,
                    "senderId": claims["userId"],
                    "role": claims["role"],
                    "message": text,
                    "timestamp": message.timestamp.isoformat(),
                },
            )
    except WebSocketDisconnect:
        pass
    finally:
        room_manager.disconnect(room_id, websocket)
