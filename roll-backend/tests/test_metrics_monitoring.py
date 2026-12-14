"""Tests for Prometheus /metrics endpoint and custom application instrumentation."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from app.core.cache import cache
from app.core.metrics import (
    cache_coalesced_total,
    cache_hits_total,
    cache_misses_total,
    sse_active_subscribers,
    ws_active_connections,
)
from app.main import app
from app.services.room_service import room_manager


def _metric_value(sample) -> float:
    return float(sample._value.get())


def test_metrics_endpoint_records_http_requests(test_db):
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/job/nonexistent-uuid-1234/detail").status_code in (404, 401)
        resp = client.get("/metrics")
        assert resp.status_code == 200
        body = resp.text
        assert "freelancebase_http_requests_total" in body
        assert "freelancebase_http_request_duration_seconds" in body
        assert "freelancebase_ws_active_connections" in body
        assert "freelancebase_sse_active_subscribers" in body
        assert "nonexistent-uuid-1234" not in body


async def test_cache_metrics_track_hits_misses_and_coalescing(test_db):
    await cache.clear()
    hits_before = _metric_value(cache_hits_total.labels(namespace="open_jobs"))
    misses_before = _metric_value(cache_misses_total.labels(namespace="open_jobs"))
    coalesced_before = _metric_value(cache_coalesced_total.labels(namespace="open_jobs"))

    async def slow_loader():
        await asyncio.sleep(0.03)
        return {"items": [1, 2]}

    key = "open_jobs:metrics_test"
    res1, res2, res3 = await asyncio.gather(
        cache.coalesce(key, slow_loader, 30),
        cache.coalesce(key, slow_loader, 30),
        cache.coalesce(key, slow_loader, 30),
    )
    assert res1 == res2 == res3 == {"items": [1, 2]}
    cached = await cache.coalesce(key, slow_loader, 30)
    assert cached == {"items": [1, 2]}

    assert _metric_value(cache_misses_total.labels(namespace="open_jobs")) == misses_before + 1
    assert _metric_value(cache_coalesced_total.labels(namespace="open_jobs")) == coalesced_before + 2
    assert _metric_value(cache_hits_total.labels(namespace="open_jobs")) == hits_before + 1


async def test_sse_subscriber_gauge_updates():
    before = _metric_value(sse_active_subscribers)
    async with cache.subscribe_notifications("user-metrics-test"):
        assert _metric_value(sse_active_subscribers) == before + 1
    assert _metric_value(sse_active_subscribers) == before


async def test_ws_active_connections_gauge_updates():
    class DummyWebSocket:
        async def accept(self) -> None:
            return None

    ws = DummyWebSocket()
    before = _metric_value(ws_active_connections)
    await room_manager.connect("room-metrics-test", ws)  # type: ignore[arg-type]
    assert _metric_value(ws_active_connections) == before + 1
    room_manager.disconnect("room-metrics-test", ws)  # type: ignore[arg-type]
    assert _metric_value(ws_active_connections) == before
    # Idempotent disconnect should not decrement again.
    room_manager.disconnect("room-metrics-test", ws)  # type: ignore[arg-type]
    assert _metric_value(ws_active_connections) == before
