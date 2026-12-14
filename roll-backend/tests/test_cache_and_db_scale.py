"""Tests for DB cache-aside, O(1) invalidation, singleflight, and read-replica config."""

from __future__ import annotations

import asyncio
import time

from fastapi.testclient import TestClient

from app.core.cache import cache
from app.core.config import Settings, get_settings
from app.core.db import _build_engine
from app.main import app
from tests.conftest import register_user


async def test_singleflight_coalesce_runs_loader_once():
    await cache.clear()
    calls = 0

    async def slow_loader():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {"items": [1, 2, 3]}

    results = await asyncio.gather(
        *[cache.coalesce("sf:test:key", slow_loader, 30) for _ in range(12)]
    )
    assert calls == 1
    assert all(r == {"items": [1, 2, 3]} for r in results)

    # Subsequent call hits cache directly
    again = await cache.coalesce("sf:test:key", slow_loader, 30)
    assert calls == 1
    assert again == {"items": [1, 2, 3]}


def test_open_jobs_profile_dashboard_and_notifications_cache_invalidation(test_db, monkeypatch):
    with TestClient(app) as c_client, TestClient(app) as f_client:
        c_info = register_user(
            c_client,
            email="cache-client@example.com",
            password="password123",
            name="Cache Client",
            role="client",
        )
        f_info = register_user(
            f_client,
            email="cache-free@example.com",
            password="password123",
            name="Cache Free",
            role="freelancer",
        )

        # Warm open_jobs cache (empty)
        r0 = f_client.get("/api/jobs/open")
        assert r0.status_code == 200
        assert r0.json()["total"] == 0

        # Create job -> bumps open_jobs version -> next read sees the new job immediately
        j_res = c_client.post(
            "/api/job/create",
            json={
                "title": "Cached Job",
                "description": "Verify cache invalidation",
                "category": "Backend",
                "budget": 900,
                "budgetType": "fixed",
                "deadline": "2030-01-01T00:00:00Z",
            },
        )
        assert j_res.status_code == 200
        job_id = j_res.json()["data"]["jobId"]

        r1 = f_client.get("/api/jobs/open")
        assert r1.status_code == 200
        assert r1.json()["total"] == 1
        assert r1.json()["data"][0]["title"] == "Cached Job"

        # Warm job & profile caches, then mutate and verify immediate invalidation
        assert f_client.get(f"/api/job/{job_id}").json()["data"]["title"] == "Cached Job"
        assert (
            c_client.patch(
                f"/api/job/edit/{job_id}", json={"title": "Cached Job Updated"}
            ).status_code
            == 200
        )
        assert f_client.get(f"/api/job/{job_id}").json()["data"]["title"] == "Cached Job Updated"

        # Profile cache hit + invalidation on edit
        f_id = f_info["user"]["id"]
        assert f_client.get(f"/api/profile/{f_id}").status_code == 200
        assert c_client.patch("/api/user/edit", json={"bio": "New Bio"}).status_code == 200
        assert c_client.get(f"/api/profile/{c_info['user']['id']}").json()["user"]["bio"] == "New Bio"

        # Notifications cache invalidation on proposal + markAllRead
        assert c_client.get("/api/notifications").json()["unreadCount"] == 0
        assert (
            f_client.post(
                "/api/proposal",
                json={
                    "jobId": job_id,
                    "message": "Bid",
                    "proposedAmount": 900,
                    "estimatedDays": 5,
                },
            ).status_code
            == 200
        )
        assert c_client.get("/api/notifications").json()["unreadCount"] == 1
        assert c_client.patch("/api/notifications", json={"action": "markAllRead"}).status_code == 200
        assert c_client.get("/api/notifications").json()["unreadCount"] == 0


def test_read_replica_and_pgbouncer_settings():
    s = Settings(
        database_url="postgresql://user:pw@primary:5432/app",
        read_database_url="postgres://user:pw@replica:5432/app",
        db_pgbouncer=True,
    )
    assert s.normalized_database_url == "postgresql+asyncpg://user:pw@primary:5432/app"
    assert s.normalized_read_database_url == "postgresql+asyncpg://user:pw@replica:5432/app"
    eng = _build_engine(s.normalized_read_database_url, s)
    assert eng.url.host == "replica"


async def test_cache_60s_max_ttl_and_reaper_free():
    await cache.clear()
    max_ttl = get_settings().cache_max_ttl_seconds
    assert max_ttl == 60

    # Even if a caller asks for 600s, it is clamped to <= 60s
    await cache.set_json("ttl:test", {"ok": True}, 600)
    expires_at, _ = cache._memory["ttl:test"]
    assert expires_at - time.monotonic() <= 60.5

    # Simulate 60s of inactivity: reaper frees expired entry
    cache._memory["ttl:test"] = (time.monotonic() - 1.0, '{"ok": true}')
    freed = cache.purge_expired()
    assert freed == 1
    assert await cache.get_json("ttl:test") is None


def test_keyset_cursor_pagination_sse_and_cdn_headers(test_db):
    with TestClient(app) as c_client, TestClient(app) as f_client:
        c_info = register_user(
            c_client,
            email="cursor-client@example.com",
            password="password123",
            name="Cursor Client",
            role="client",
        )
        register_user(
            f_client,
            email="cursor-free@example.com",
            password="password123",
            name="Cursor Free",
            role="freelancer",
        )

        # Create 14 jobs so page size (12) produces a nextCursor
        created_ids = []
        for i in range(14):
            res = c_client.post(
                "/api/job/create",
                json={
                    "title": f"Cursor Job {i:02d}",
                    "description": "Cursor test",
                    "category": "Tech",
                    "budget": 100 + i,
                    "budgetType": "fixed",
                    "deadline": "2030-01-01T00:00:00Z",
                },
            )
            assert res.status_code == 200
            created_ids.append(res.json()["data"]["jobId"])

        p1 = f_client.get("/api/jobs/open", params={"includeTotal": "false"})
        assert p1.status_code == 200
        body1 = p1.json()
        assert len(body1["data"]) == 12
        assert body1["nextCursor"] is not None

        p2 = f_client.get(
            "/api/jobs/open",
            params={"cursor": body1["nextCursor"], "includeTotal": "false"},
        )
        assert p2.status_code == 200
        body2 = p2.json()
        assert len(body2["data"]) == 2
        assert body2["nextCursor"] is None

        # Ensure zero overlap across cursor pages
        ids1 = {j["jobId"] for j in body1["data"]}
        ids2 = {j["jobId"] for j in body2["data"]}
        assert ids1.isdisjoint(ids2)
        assert len(ids1 | ids2) == 14

        # Public CDN Cache-Control headers
        sm = c_client.get("/api/sitemap-data")
        assert sm.status_code == 200
        assert "s-maxage=60" in sm.headers.get("cache-control", "")

        prof = c_client.get(f"/api/profile/{c_info['user']['id']}")
        assert prof.status_code == 200
        assert "s-maxage=60" in prof.headers.get("cache-control", "")

        meta = c_client.get(f"/api/job/{created_ids[0]}/meta")
        assert meta.status_code == 200
        assert "s-maxage=60" in meta.headers.get("cache-control", "")

        # SSE notifications stream delivers initial snapshot event
        with c_client.stream("GET", "/api/notifications/stream") as stream:
            assert stream.status_code == 200
            assert "text/event-stream" in stream.headers.get("content-type", "")
            lines = []
            for line in stream.iter_lines():
                lines.append(line)
                if line == "" and any(l.startswith("data:") for l in lines):
                    break
            assert any(l == "event: notifications" for l in lines)
            assert any('"unreadCount": 0' in l for l in lines)


async def test_init_db_acquires_advisory_lock_for_postgres(monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from app.core import db as app_db

    events: list[str] = []

    class FakeConn:
        dialect = SimpleNamespace(name="postgresql")

        async def execute(self, stmt):
            events.append(f"exec:{stmt.text}")

        async def run_sync(self, fn):
            events.append(f"sync:{fn.__name__}")

    class FakeEngine:
        @asynccontextmanager
        async def begin(self):
            yield FakeConn()

    monkeypatch.setattr(app_db, "engine", FakeEngine())
    await app_db.init_db()

    assert events[0].startswith("exec:SELECT pg_advisory_xact_lock(")
    assert events[1] == "sync:create_all"
    assert any("pg_trgm" in e for e in events[2:])
