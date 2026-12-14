"""Auth and user/profile endpoint tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def _signup(client: TestClient, *, email="alice@example.com", password="secret123", name="Alice"):
    return client.post(
        "/api/auth/sign-up",
        json={"name": name, "email": email, "password": password},
    )


def _signin(client: TestClient, *, email="alice@example.com", password="secret123"):
    return client.post(
        "/api/auth/sign-in",
        json={"email": email, "password": password},
    )


def test_signup_session_signout_signin_flow(client: TestClient):
    # Sign up -> cookie set + token + user
    resp = _signup(client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["user"]["email"] == "alice@example.com"
    assert body["user"]["name"] == "Alice"
    assert "token" in body and body["token"]
    # Cookie should be set
    assert "fb_session" in resp.cookies
    assert resp.cookies["fb_session"] == body["token"]

    # Session should return the user (cookie jar carries it)
    sess = client.get("/api/auth/session")
    assert sess.status_code == 200
    sess_body = sess.json()
    assert sess_body["user"] is not None
    assert sess_body["user"]["email"] == "alice@example.com"
    assert sess_body["user"]["id"] == body["user"]["id"]

    # Sign out clears cookie and session becomes anonymous
    out = client.post("/api/auth/sign-out")
    assert out.status_code == 200
    assert out.json()["success"] is True

    # After sign-out, session should report no user
    sess2 = client.get("/api/auth/session")
    assert sess2.status_code == 200
    assert sess2.json()["user"] is None

    # Sign in verifies password and restores session
    signin = _signin(client, password="secret123")
    assert signin.status_code == 200
    signin_body = signin.json()
    assert signin_body["user"]["email"] == "alice@example.com"
    assert signin_body["token"]

    sess3 = client.get("/api/auth/session")
    assert sess3.status_code == 200
    assert sess3.json()["user"]["email"] == "alice@example.com"


def test_signup_duplicate_email_409(client: TestClient):
    first = _signup(client, email="dup@example.com")
    assert first.status_code == 201

    second = _signup(client, email="dup@example.com", password="otherpass")
    assert second.status_code == 409
    detail = second.json()
    # handler normalizes detail/message/error
    assert "already exists" in (detail.get("message") or "").lower()


def test_signin_invalid_password_401(client: TestClient):
    resp = _signup(client, email="bob@example.com", password="correcthorsebattery")
    assert resp.status_code == 201

    bad = _signin(client, email="bob@example.com", password="wrong-password")
    assert bad.status_code == 401
    body = bad.json()
    assert "invalid" in (body.get("message") or "").lower()


def test_user_register_me_edit_profile_report_flow(auth_context):
    # Create a freelancer and a client
    freelancer_client, freelancer_info = auth_context(
        email="freelancer@example.com",
        password="pass1234",
        name="Fiona Freelance",
        role="freelancer",
    )
    client_client, client_info = auth_context(
        email="client@example.com",
        password="pass1234",
        name="Carl Client",
        role="client",
    )

    # /api/user/me for freelancer
    me = freelancer_client.get("/api/user/me")
    assert me.status_code == 200
    me_data = me.json()
    assert me_data["success"] is True
    assert me_data["data"]["role"] == "freelancer"
    assert me_data["data"]["firstName"] == "Fiona"
    assert me_data["data"]["bio"] == "freelancer bio"
    assert "python" in me_data["data"]["skills"]

    # /api/user/me for client
    me_client = client_client.get("/api/user/me")
    assert me_client.status_code == 200
    assert me_client.json()["data"]["role"] == "client"
    assert me_client.json()["data"]["companyName"] == "Acme Inc"

    # Edit freelancer profile
    edit = freelancer_client.patch(
        "/api/user/edit",
        json={"bio": "Updated bio", "skills": ["python", "react"], "experienceLevel": "expert"},
    )
    assert edit.status_code == 200
    assert edit.json()["success"] is True

    me_after = freelancer_client.get("/api/user/me")
    assert me_after.json()["data"]["bio"] == "Updated bio"
    assert me_after.json()["data"]["skills"] == ["python", "react"]
    assert me_after.json()["data"]["experienceLevel"] == "expert"

    # Edit client profile
    edit_client = client_client.patch(
        "/api/user/edit",
        json={"bio": "Client updated", "companyName": "Acme Corp"},
    )
    assert edit_client.status_code == 200
    me_client_after = client_client.get("/api/user/me")
    assert me_client_after.json()["data"]["bio"] == "Client updated"
    assert me_client_after.json()["data"]["companyName"] == "Acme Corp"

    # Public profile endpoint includes projects list
    freelancer_id = freelancer_info["user"]["id"]
    profile = client_client.get(f"/api/profile/{freelancer_id}")
    assert profile.status_code == 200
    profile_body = profile.json()
    assert profile_body["success"] is True
    assert profile_body["user"]["userId"] == freelancer_id
    assert profile_body["user"]["role"] == "freelancer"
    assert isinstance(profile_body["projects"], list)

    # Report flow: need a job owned by the reporting client targeting the freelancer
    job_resp = client_client.post(
        "/api/job/create",
        json={
            "title": "Reportable job",
            "description": "A job to be reported",
            "category": "Testing",
            "budget": 100,
            "budgetType": "fixed",
            "deadline": "2030-01-01T00:00:00Z",
        },
    )
    assert job_resp.status_code == 200
    job_id = job_resp.json()["data"]["jobId"]

    report = client_client.post(
        "/api/user/report",
        json={
            "reportedId": freelancer_id,
            "reason": "Spammy behavior",
            "jobId": job_id,
        },
    )
    assert report.status_code == 200
    report_body = report.json()
    assert report_body["success"] is True
    assert "cancel" in report_body["message"].lower()

    # Job should now be cancelled
    job_detail = client_client.get(f"/api/job/{job_id}")
    assert job_detail.status_code == 200
    assert job_detail.json()["data"]["status"] == "cancelled"

    # Duplicate report for same job should 409
    dup = client_client.post(
        "/api/user/report",
        json={
            "reportedId": freelancer_id,
            "reason": "Again",
            "jobId": job_id,
        },
    )
    assert dup.status_code == 409


def test_register_invalid_role_400_and_idempotent(client: TestClient):
    # Sign up a fresh user (no role registered yet)
    resp = _signup(client, email="newuser@example.com", password="pw12345", name="New User")
    assert resp.status_code == 201
    token = resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Invalid role -> 400
    bad = client.post(
        "/api/user/register",
        json={"firstName": "New", "role": "admin", "bio": "x"},
        headers=headers,
    )
    assert bad.status_code == 400
    assert "role" in (bad.json().get("message") or "").lower()

    # Valid registration
    ok = client.post(
        "/api/user/register",
        json={"firstName": "New", "role": "client", "bio": "hi"},
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.json()["success"] is True

    # Idempotent re-register
    again = client.post(
        "/api/user/register",
        json={"firstName": "New", "role": "client", "bio": "hi again"},
        headers=headers,
    )
    assert again.status_code == 200
    body = again.json()
    assert body["success"] is True
    assert "already" in (body.get("message") or "").lower()

    # Role should remain the original one
    me = client.get("/api/user/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["data"]["role"] == "client"
