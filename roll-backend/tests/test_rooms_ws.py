"""Room REST and WebSocket tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import issue_room_token, verify_room_token
from app.main import app


def _register(client: TestClient, *, email: str, password: str, name: str, role: str) -> dict:
    resp = client.post("/api/auth/sign-up", json={"name": name, "email": email, "password": password})
    if resp.status_code == 409:
        resp = client.post("/api/auth/sign-in", json={"email": email, "password": password})
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()
    reg = {
        "firstName": name.split()[0],
        "lastName": "Test",
        "role": role,
        "bio": f"{role} bio",
    }
    if role == "freelancer":
        reg.update({"skills": ["python"], "experienceLevel": "intermediate", "portfolio": []})
    else:
        reg.update({"companyName": "TestCo", "companyWebsite": "https://test.co"})
    r = client.post("/api/user/register", json=reg)
    assert r.status_code == 200, r.text
    return data


def test_room_token_issue_and_verify():
    settings = get_settings()
    token = issue_room_token("user-123", "client", "room-abc")
    claims = verify_room_token(token)

    assert claims is not None
    assert claims["userId"] == "user-123"
    assert claims["role"] == "client"
    assert claims["roomId"] == "room-abc"
    assert "exp" in claims

    # Forged token (wrong secret) -> None
    forged = jwt.encode(
        {
            "userId": "user-123",
            "role": "client",
            "roomId": "room-abc",
            "type": "room",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        "wrong-secret",
        algorithm=settings.jwt_algorithm,
    )
    assert verify_room_token(forged) is None

    # Expired token -> None
    expired = jwt.encode(
        {
            "userId": "user-123",
            "role": "client",
            "roomId": "room-abc",
            "type": "room",
            "exp": datetime.now(timezone.utc) - timedelta(seconds=10),
        },
        settings.effective_jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    assert verify_room_token(expired) is None

    # Malformed / wrong type / missing fields -> None
    assert verify_room_token(None) is None
    assert verify_room_token("") is None
    assert verify_room_token("not-a-jwt") is None

    wrong_type = jwt.encode(
        {
            "userId": "user-123",
            "role": "client",
            "roomId": "room-abc",
            "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        settings.effective_jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    assert verify_room_token(wrong_type) is None

    missing_room = jwt.encode(
        {
            "userId": "user-123",
            "role": "client",
            "type": "room",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        settings.effective_jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    assert verify_room_token(missing_room) is None

    bad_role = jwt.encode(
        {
            "userId": "user-123",
            "role": "admin",
            "roomId": "room-abc",
            "type": "room",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        settings.effective_jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    assert verify_room_token(bad_role) is None


def test_room_rest_access_control(auth_context):
    client_client, client_info = auth_context(
        email="roomclient@example.com", password="pass1234", name="Rita Client", role="client"
    )
    freelancer_client, freelancer_info = auth_context(
        email="roomfreelancer@example.com",
        password="pass1234",
        name="Ron Freelance",
        role="freelancer",
    )
    outsider_client, outsider_info = auth_context(
        email="outsider@example.com", password="pass1234", name="Olive Outsider", role="client"
    )

    # Create job owned by client
    job_resp = client_client.post(
        "/api/job/create",
        json={
            "title": "Chat job",
            "description": "Job for room tests",
            "category": "Web",
            "budget": 200,
            "budgetType": "fixed",
            "deadline": "2030-01-01T00:00:00Z",
        },
    )
    assert job_resp.status_code == 200
    job_id = job_resp.json()["data"]["jobId"]

    # Unauthenticated access -> 401
    anon = TestClient(app)
    anon_resp = anon.get(f"/api/room/{job_id}")
    assert anon_resp.status_code == 401

    # Missing job -> 404
    missing = client_client.get("/api/room/nonexistent-room-id")
    assert missing.status_code == 404

    # Non-participant -> 403
    forbidden = outsider_client.get(f"/api/room/{job_id}")
    assert forbidden.status_code == 403

    # Participant (client, even before freelancer assigned) -> 200
    ok = client_client.get(f"/api/room/{job_id}")
    assert ok.status_code == 200
    body = ok.json()
    assert body["roomId"] == job_id
    assert body["messages"] == []

    # Assign freelancer by going through proposal + accept flow so they become participant
    prop = freelancer_client.post(
        "/api/proposal",
        json={
            "jobId": job_id,
            "message": "I'll take it",
            "proposedAmount": 180,
            "estimatedDays": 5,
        },
    )
    assert prop.status_code == 200
    proposal_id = prop.json()["data"]["proposalId"]
    accept = client_client.patch(f"/api/action-proposal/{proposal_id}/accept?jobId={job_id}")
    assert accept.status_code == 200

    # Freelancer is now a participant -> 200
    ok_freelancer = freelancer_client.get(f"/api/room/{job_id}")
    assert ok_freelancer.status_code == 200
    assert ok_freelancer.json()["roomId"] == job_id


def test_room_socket_token_and_websocket_chat(auth_context):
    client_client, client_info = auth_context(
        email="wsc@example.com", password="pass1234", name="Wendy Client", role="client"
    )
    freelancer_client, freelancer_info = auth_context(
        email="wsf@example.com", password="pass1234", name="Walt Freelance", role="freelancer"
    )

    # Create job and assign freelancer
    job_resp = client_client.post(
        "/api/job/create",
        json={
            "title": "WS job",
            "description": "Job for websocket",
            "category": "Realtime",
            "budget": 300,
            "budgetType": "fixed",
            "deadline": "2030-02-01T00:00:00Z",
        },
    )
    assert job_resp.status_code == 200
    job_id = job_resp.json()["data"]["jobId"]

    prop = freelancer_client.post(
        "/api/proposal",
        json={
            "jobId": job_id,
            "message": "Ready",
            "proposedAmount": 250,
            "estimatedDays": 3,
        },
    )
    assert prop.status_code == 200
    proposal_id = prop.json()["data"]["proposalId"]
    accept = client_client.patch(f"/api/action-proposal/{proposal_id}/accept?jobId={job_id}")
    assert accept.status_code == 200

    # Fetch socket tokens
    c_tok_resp = client_client.get(f"/api/room/{job_id}/socket-token")
    assert c_tok_resp.status_code == 200
    client_token = c_tok_resp.json()["token"]
    assert isinstance(client_token, str) and client_token

    f_tok_resp = freelancer_client.get(f"/api/room/{job_id}/socket-token")
    assert f_tok_resp.status_code == 200
    freelancer_token = f_tok_resp.json()["token"]
    assert isinstance(freelancer_token, str) and freelancer_token

    # Invalid token should be rejected (server closes with 4401)
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect) as invalid_info:
        with client_client.websocket_connect(f"/ws/room/{job_id}?token=invalid"):
            pass
    assert invalid_info.value.code == 4401

    # Wrong-room token should be rejected as well
    wrong_room_token = issue_room_token(client_info["user"]["id"], "client", "some-other-room")
    with pytest.raises(WebSocketDisconnect) as wrong_room_info:
        with client_client.websocket_connect(f"/ws/room/{job_id}?token={wrong_room_token}"):
            pass
    assert wrong_room_info.value.code == 4401

    # Valid client connection: receives roomJoined, broadcasts a chatMessage,
    # persists it to SQLite, and the same message appears via GET /api/room/{id}.
    with client_client.websocket_connect(f"/ws/room/{job_id}?token={client_token}") as ws_client:
        joined = ws_client.receive_json()
        assert joined["type"] == "roomJoined"
        assert joined["roomId"] == job_id

        ws_client.send_json({"type": "chatMessage", "message": "Hello from client"})
        msg = ws_client.receive_json()
        assert msg["type"] == "chatMessage"
        assert msg["message"] == "Hello from client"
        assert msg["senderId"] == client_info["user"]["id"]
        assert msg["role"] == "client"
        assert "_id" in msg
        assert "timestamp" in msg

    room_resp = client_client.get(f"/api/room/{job_id}")
    assert room_resp.status_code == 200
    messages = room_resp.json()["messages"]
    assert len(messages) == 1
    assert messages[0]["message"] == "Hello from client"
    assert messages[0]["senderId"] == client_info["user"]["id"]
    assert messages[0]["role"] == "client"
    assert messages[0]["timestamp"]

    # Valid freelancer connection: role and senderId come from the token, not payload.
    with freelancer_client.websocket_connect(f"/ws/room/{job_id}?token={freelancer_token}") as ws_freelancer:
        joined_f = ws_freelancer.receive_json()
        assert joined_f["type"] == "roomJoined"
        assert joined_f["roomId"] == job_id

        ws_freelancer.send_json({"type": "chatMessage", "message": "Hello from freelancer"})
        msg_f = ws_freelancer.receive_json()
        assert msg_f["type"] == "chatMessage"
        assert msg_f["message"] == "Hello from freelancer"
        assert msg_f["senderId"] == freelancer_info["user"]["id"]
        assert msg_f["role"] == "freelancer"

    # Both messages are persisted and returned in order.
    room_resp2 = freelancer_client.get(f"/api/room/{job_id}")
    assert room_resp2.status_code == 200
    messages2 = room_resp2.json()["messages"]
    assert len(messages2) == 2
    assert [m["message"] for m in messages2] == ["Hello from client", "Hello from freelancer"]
    assert messages2[1]["senderId"] == freelancer_info["user"]["id"]
    assert messages2[1]["role"] == "freelancer"
