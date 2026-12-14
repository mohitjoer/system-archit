"""End-to-end integration test script for CI and local stack verification.

Verifies health, PostgreSQL pg_trgm indexes (when DATABASE_URL is postgres),
SSR pages + /sitemap.xml, Next.js /api proxy, auth cookies, CSRF rejection,
job creation + search, proposal accept locking, WebSocket chat, SSE notifications,
job completion, and GDPR export/erasure.
"""

from __future__ import annotations

import asyncio
import json
import os
from uuid import uuid4

import asyncpg
import httpx
import websockets


async def _wait_for_ok(client: httpx.AsyncClient, url: str, attempts: int = 40) -> httpx.Response:
    last_exc: Exception | None = None
    for _ in range(attempts):
        try:
            resp = await client.get(url)
            if resp.status_code == 200:
                return resp
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
        await asyncio.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for 200 OK from {url} (last error: {last_exc})")


async def _check_postgres_indexes(database_url: str) -> None:
    if not database_url.startswith(("postgres://", "postgresql://", "postgresql+asyncpg://")):
        return
    dsn = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'jobs'"
        )
        names = {r["indexname"] for r in rows}
        expected = {"ix_jobs_title_trgm", "ix_jobs_desc_trgm", "ix_jobs_cat_trgm"}
        missing = expected - names
        assert not missing, f"Missing PostgreSQL pg_trgm GIN indexes: {missing}"
    finally:
        await conn.close()


async def main() -> None:
    backend_url = os.environ.get("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
    frontend_url = os.environ.get("FRONTEND_URL", "http://127.0.0.1:3000").rstrip("/")
    api_base = os.environ.get("API_BASE_URL", frontend_url).rstrip("/")
    ws_base = os.environ.get("WS_URL") or backend_url.replace("http://", "ws://", 1).replace("https://", "wss://", 1)
    nginx_url = os.environ.get("NGINX_URL", "").rstrip("/")
    database_url = os.environ.get("DATABASE_URL", "")

    run_id = uuid4().hex[:8]
    client_email = f"ci-client-{run_id}@example.com"
    freelancer_email = f"ci-freelancer-{run_id}@example.com"
    password = "StrongCiPassword123!"

    async with (
        httpx.AsyncClient(timeout=15.0) as probe,
        httpx.AsyncClient(base_url=api_base, timeout=15.0) as client_http,
        httpx.AsyncClient(base_url=api_base, timeout=15.0) as freelancer_http,
    ):
        health = await _wait_for_ok(probe, f"{backend_url}/health")
        assert health.json().get("status") == "ok"
        metrics = await probe.get(f"{backend_url}/metrics")
        assert metrics.status_code == 200 and "freelancebase_http_requests_total" in metrics.text

        if nginx_url:
            nh = await _wait_for_ok(probe, f"{nginx_url}/nginx-health")
            assert nh.status_code == 200
            assert (await probe.get(f"{nginx_url}/metrics")).status_code == 403
            assert (await probe.get(f"{nginx_url}/health")).status_code == 200
            assert (await probe.get(f"{nginx_url}/")).status_code == 200
            assert (await probe.get(f"{nginx_url}/api/jobs/open")).status_code == 401
            assert (await probe.get(f"{nginx_url}/api/sitemap-data")).status_code == 200
            assert (await probe.get(f"{nginx_url}/sitemap.xml")).status_code == 200

        await _check_postgres_indexes(database_url)

        home = await _wait_for_ok(probe, f"{frontend_url}/")
        assert home.status_code == 200
        sitemap = await probe.get(f"{frontend_url}/sitemap.xml")
        assert sitemap.status_code == 200 and "<urlset" in sitemap.text

        # Sign up + register Client and Freelancer through the API/proxy
        su_c = await client_http.post(
            "/api/auth/sign-up",
            json={"name": "CI Client", "email": client_email, "password": password},
        )
        assert su_c.status_code == 201, su_c.text
        reg_c = await client_http.post(
            "/api/user/register",
            json={
                "firstName": "CI",
                "lastName": "Client",
                "role": "client",
                "bio": "Client bio",
                "companyName": "CI Corp",
                "companyWebsite": "https://example.com",
            },
        )
        assert reg_c.status_code == 200, reg_c.text

        sess = await client_http.get("/api/auth/session")
        assert sess.status_code == 200 and sess.json()["user"]["email"] == client_email

        # CSRF check: cookie-authenticated mutation with untrusted Origin -> 403
        csrf = await client_http.post(
            "/api/job/create",
            headers={"Origin": "https://untrusted.example.com"},
            json={
                "title": "Blocked",
                "description": "Blocked",
                "category": "Web",
                "budget": 100,
                "budgetType": "fixed",
                "deadline": "2030-01-01T00:00:00Z",
            },
        )
        assert csrf.status_code == 403, f"Expected 403 CSRF rejection, got {csrf.status_code}"

        su_f = await freelancer_http.post(
            "/api/auth/sign-up",
            json={"name": "CI Freelancer", "email": freelancer_email, "password": password},
        )
        assert su_f.status_code == 201, su_f.text
        reg_f = await freelancer_http.post(
            "/api/user/register",
            json={
                "firstName": "CI",
                "lastName": "Freelancer",
                "role": "freelancer",
                "bio": "Freelancer bio",
                "skills": ["python", "fastapi"],
                "experienceLevel": "intermediate",
                "portfolio": [],
            },
        )
        assert reg_f.status_code == 200, reg_f.text

        # Create job + search open jobs (exercises pg_trgm + keyset + cache)
        job_resp = await client_http.post(
            "/api/job/create",
            json={
                "title": f"Analytics Dashboard {run_id}",
                "description": "Build a real-time analytics dashboard",
                "category": "Web Development",
                "budget": 600,
                "budgetType": "fixed",
                "deadline": "2030-06-01T00:00:00Z",
            },
        )
        assert job_resp.status_code == 200, job_resp.text
        job_id = job_resp.json()["data"]["jobId"]

        search_resp = await freelancer_http.get(f"/api/jobs/open?search={run_id}")
        assert search_resp.status_code == 200
        assert any(j["jobId"] == job_id for j in search_resp.json()["data"])

        # Proposal submit + accept (SELECT ... FOR UPDATE)
        prop_resp = await freelancer_http.post(
            "/api/proposal",
            json={
                "jobId": job_id,
                "message": "Ready to deliver this dashboard",
                "proposedAmount": 550,
                "estimatedDays": 7,
            },
        )
        assert prop_resp.status_code == 200, prop_resp.text
        proposal_id = prop_resp.json()["data"]["proposalId"]

        accept_resp = await client_http.patch(
            f"/api/action-proposal/{proposal_id}/accept?jobId={job_id}"
        )
        assert accept_resp.status_code == 200, accept_resp.text

        # SSE notifications stream receives initial event
        async with freelancer_http.stream("GET", "/api/notifications/stream") as sse:
            assert sse.status_code == 200
            lines = []
            async for line in sse.aiter_lines():
                lines.append(line)
                if line.startswith("data: "):
                    payload = json.loads(line.removeprefix("data: "))
                    assert payload.get("success") is True and "data" in payload and "unreadCount" in payload
                    break
            assert lines, "Expected SSE notification snapshot"

        # WebSocket chat send + verify encrypted persistence via GET /api/room/{job_id}
        tok_resp = await client_http.get(f"/api/room/{job_id}/socket-token")
        assert tok_resp.status_code == 200, tok_resp.text
        room_token = tok_resp.json()["token"]

        async with websockets.connect(f"{ws_base}/ws/room/{job_id}?token={room_token}") as ws:
            joined = json.loads(await ws.recv())
            assert joined["type"] == "roomJoined"
            await ws.send(json.dumps({"type": "chatMessage", "message": "hello ci ws"}))
            echoed = json.loads(await ws.recv())
            assert echoed["type"] == "chatMessage" and echoed["message"] == "hello ci ws"

        room_hist = await freelancer_http.get(f"/api/room/{job_id}")
        assert room_hist.status_code == 200
        assert any(m["message"] == "hello ci ws" for m in room_hist.json()["messages"])

        # Dual completion confirmation
        c_done = await client_http.patch(
            f"/api/job/{job_id}/confirm-completion", json={"role": "client"}
        )
        assert c_done.status_code == 200, c_done.text
        f_done = await freelancer_http.patch(
            f"/api/job/{job_id}/confirm-completion", json={"role": "freelancer"}
        )
        assert f_done.status_code == 200 and f_done.json()["job"]["status"] == "completed"

        # GDPR export, sign-out, sign-in, and GDPR erasure
        exp = await client_http.get("/api/user/export")
        assert exp.status_code == 200
        assert exp.json()["data"]["account"]["email"] == client_email

        assert (await client_http.post("/api/auth/sign-out")).status_code == 200
        assert (await client_http.get("/api/auth/session")).json()["user"] is None
        assert (
            await client_http.post(
                "/api/auth/sign-in", json={"email": client_email, "password": password}
            )
        ).status_code == 200

        assert (await client_http.delete("/api/user/me")).status_code == 200
        assert (await freelancer_http.delete("/api/user/me")).status_code == 200

        print("CI_E2E_ALL_PASSED")


if __name__ == "__main__":
    asyncio.run(main())
