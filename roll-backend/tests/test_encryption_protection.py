"""Tests for field-level AES-256-GCM encryption and data protection controls."""

from __future__ import annotations

import asyncio
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.encryption import (
    ENVELOPE_PREFIX,
    blind_index,
    decrypt_field,
    encrypt_field,
)
from app.core.security import auth_rate_limiter
from app.main import app
from tests.conftest import register_user


def test_aes_gcm_roundtrip_aad_and_tamper():
    ct1 = encrypt_field("sensitive-text", aad="room:123")
    ct2 = encrypt_field("sensitive-text", aad="room:123")
    assert ct1.startswith(ENVELOPE_PREFIX)
    assert ct1 != ct2  # unique random 96-bit nonce per encryption
    assert decrypt_field(ct1, aad="room:123") == "sensitive-text"

    # Wrong AAD or tampered ciphertext fails authentication
    with pytest.raises(ValueError):
        decrypt_field(ct1, aad="room:999")
    with pytest.raises(ValueError):
        decrypt_field(ct1[:-4] + "AAAA", aad="room:123")

    # Legacy unencrypted values pass through
    assert decrypt_field("legacy plaintext", aad="room:123") == "legacy plaintext"

    # Blind index is deterministic and case/whitespace normalized
    assert blind_index(" Alice@Example.COM ") == blind_index("alice@example.com")


def test_pii_chat_and_reports_are_encrypted_at_rest(test_db):
    with TestClient(app) as client_user, TestClient(app) as freelancer_user:
        c_info = register_user(
            client_user,
            email="enc-client@example.com",
            password="password123",
            name="Enc Client",
            role="client",
        )
        f_info = register_user(
            freelancer_user,
            email="enc-free@example.com",
            password="password123",
            name="Enc Free",
            role="freelancer",
        )

        # Create job, submit proposal, accept proposal so chat room is authorized
        job_res = client_user.post(
            "/api/job/create",
            json={
                "title": "Encrypted Chat Job",
                "description": "Test encrypted persistence",
                "category": "Security",
                "budget": 500,
                "budgetType": "fixed",
                "deadline": "2030-01-01T00:00:00Z",
            },
        )
        assert job_res.status_code == 200
        job_id = job_res.json()["data"]["jobId"]

        prop_res = freelancer_user.post(
            "/api/proposal",
            json={
                "jobId": job_id,
                "message": "Proposal",
                "proposedAmount": 500,
                "estimatedDays": 3,
            },
        )
        prop_id = prop_res.json()["data"]["proposalId"]
        assert (
            client_user.patch(
                f"/api/action-proposal/{prop_id}/accept", params={"jobId": job_id}
            ).status_code
            == 200
        )

        # Send private chat via REST and WebSocket
        secret_msg_rest = "Confidential API key details"
        assert (
            client_user.post(
                f"/api/room/{job_id}", json={"message": secret_msg_rest}
            ).status_code
            == 200
        )

        tok = freelancer_user.get(f"/api/room/{job_id}/socket-token").json()["token"]
        secret_msg_ws = "Private deliverables link"
        with freelancer_user.websocket_connect(f"/ws/room/{job_id}?token={tok}") as ws:
            assert ws.receive_json()["type"] == "roomJoined"
            ws.send_json({"type": "chatMessage", "message": secret_msg_ws})
            evt = ws.receive_json()
            assert evt["message"] == secret_msg_ws

        # API reads decrypted messages
        msgs = client_user.get(f"/api/room/{job_id}").json()["messages"]
        assert [m["message"] for m in msgs] == [secret_msg_rest, secret_msg_ws]

        # Submit confidential report
        secret_reason = "Confidential harassment evidence"
        rep_res = freelancer_user.post(
            "/api/user/report",
            json={
                "reportedId": c_info["user"]["id"],
                "reason": secret_reason,
                "jobId": job_id,
            },
        )
        assert rep_res.status_code == 200

        # Export returns decrypted email & report reason, never passwordHash
        export_res = freelancer_user.get("/api/user/export")
        assert export_res.status_code == 200
        exported = export_res.json()["data"]
        assert exported["account"]["email"] == "enc-free@example.com"
        assert "passwordHash" not in exported["account"]
        assert exported["reportsFiled"][0]["reason"] == secret_reason

    # Verify raw SQLite rows contain ciphertext (enc:v1:...) and NOT plaintext
    conn = sqlite3.connect(test_db["db_path"])
    try:
        emails = conn.execute("SELECT email, email_hash FROM auth_users").fetchall()
        assert len(emails) == 2
        for raw_email, email_hash in emails:
            assert raw_email.startswith(ENVELOPE_PREFIX)
            assert "example.com" not in raw_email
            assert email_hash and len(email_hash) == 64

        raw_messages = [
            row[0] for row in conn.execute("SELECT message FROM room_messages").fetchall()
        ]
        assert len(raw_messages) == 2
        for raw_msg in raw_messages:
            assert raw_msg.startswith(ENVELOPE_PREFIX)
            assert secret_msg_rest not in raw_msg
            assert secret_msg_ws not in raw_msg

        raw_reasons = [
            row[0] for row in conn.execute("SELECT reason FROM reports").fetchall()
        ]
        assert len(raw_reasons) == 1
        assert raw_reasons[0].startswith(ENVELOPE_PREFIX)
        assert secret_reason not in raw_reasons[0]
    finally:
        conn.close()


def test_security_headers_csrf_rate_limit_report_auth_and_erasure(test_db):
    with TestClient(app) as client_user, TestClient(app) as other_user:
        c_info = register_user(
            client_user,
            email="sec-client@example.com",
            password="password123",
            name="Sec Client",
            role="client",
        )
        o_info = register_user(
            other_user,
            email="sec-other@example.com",
            password="password123",
            name="Sec Other",
            role="freelancer",
        )

        # Security headers + no-store on private routes
        me_res = client_user.get("/api/user/me")
        assert me_res.status_code == 200
        assert me_res.headers.get("x-content-type-options") == "nosniff"
        assert me_res.headers.get("x-frame-options") == "DENY"
        assert "no-store" in me_res.headers.get("cache-control", "")

        # CSRF Origin check rejects untrusted origin on cookie-auth state change
        csrf_res = client_user.patch(
            "/api/user/edit",
            json={"bio": "Hijacked"},
            headers={"Origin": "https://evil.example.com"},
        )
        assert csrf_res.status_code == 403

        # Report authorization: outsider cannot report another client's job against a third user
        job_res = client_user.post(
            "/api/job/create",
            json={
                "title": "Protected Job",
                "description": "Protected",
                "category": "Tech",
                "budget": 200,
                "budgetType": "fixed",
                "deadline": "2030-01-01T00:00:00Z",
            },
        )
        job_id = job_res.json()["data"]["jobId"]

        with TestClient(app) as third_user:
            t_info = register_user(
                third_user,
                email="third@example.com",
                password="password123",
                name="Third Party",
                role="freelancer",
            )
            bad_report = other_user.post(
                "/api/user/report",
                json={
                    "reportedId": t_info["user"]["id"],
                    "reason": "Unauthorized report",
                    "jobId": job_id,
                },
            )
            assert bad_report.status_code == 403

        # Account erasure removes user profile & auth credentials and clears session
        del_res = other_user.delete("/api/user/me")
        assert del_res.status_code == 200
        assert other_user.get("/api/auth/session").json()["user"] is None
        assert other_user.get(f"/api/profile/{o_info['user']['id']}").status_code == 404
        assert (
            other_user.post(
                "/api/auth/sign-in",
                json={"email": "sec-other@example.com", "password": "password123"},
            ).status_code
            == 401
        )

        # Auth rate limiter trips at configured limit
        limit = get_settings().auth_rate_limit_per_minute
        auth_rate_limiter.reset()
        for _ in range(limit):
            r = client_user.post(
                "/api/auth/sign-in",
                json={"email": "sec-client@example.com", "password": "wrong-password"},
            )
            assert r.status_code == 401
        blocked = client_user.post(
            "/api/auth/sign-in",
            json={"email": "sec-client@example.com", "password": "wrong-password"},
        )
        assert blocked.status_code == 429
