"""Prometheus metrics and multi-worker scrape helper."""

from __future__ import annotations

import os

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)

_KNOWN_CACHE_NAMESPACES = frozenset(
    {"open_jobs", "job", "profile", "dashboard", "notif", "sitemap", "user"}
)


def cache_namespace(key: str) -> str:
    prefix = key.split(":", 1)[0].strip()
    return prefix if prefix in _KNOWN_CACHE_NAMESPACES else "other"


http_requests_total = Counter(
    "freelancebase_http_requests_total",
    "Total HTTP requests processed by FastAPI",
    labelnames=("method", "path", "status"),
)

http_request_duration_seconds = Histogram(
    "freelancebase_http_request_duration_seconds",
    "HTTP request duration in seconds",
    labelnames=("method", "path"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

ws_active_connections = Gauge(
    "freelancebase_ws_active_connections",
    "Active WebSocket room connections",
    multiprocess_mode="livesum",
)

sse_active_subscribers = Gauge(
    "freelancebase_sse_active_subscribers",
    "Active SSE notification stream subscribers",
    multiprocess_mode="livesum",
)

cache_hits_total = Counter(
    "freelancebase_cache_hits_total",
    "Total cache-aside hits",
    labelnames=("namespace",),
)

cache_misses_total = Counter(
    "freelancebase_cache_misses_total",
    "Total cache-aside misses",
    labelnames=("namespace",),
)

cache_coalesced_total = Counter(
    "freelancebase_cache_coalesced_total",
    "Concurrent cache misses coalesced via singleflight",
    labelnames=("namespace",),
)


def render_metrics() -> tuple[bytes, str]:
    """Serialize Prometheus metrics (supporting multi-worker pods when configured)."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
