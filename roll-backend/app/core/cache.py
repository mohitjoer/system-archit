"""Redis-backed cache-aside, 60s max TTL reaper, singleflight, and Pub/Sub.

Automatically falls back to an in-process async-safe TTL store and local
subscriber queues when REDIS_URL is unset or temporarily unreachable.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
import hashlib
import json
import logging
import time
from typing import Any

from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.metrics import (
    cache_coalesced_total,
    cache_hits_total,
    cache_misses_total,
    cache_namespace,
    sse_active_subscribers,
)

logger = logging.getLogger(__name__)


def hash_query_params(**params: Any) -> str:
    encoded = json.dumps(params, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def _clamp_ttl(ttl_seconds: int) -> int:
    max_ttl = max(1, int(get_settings().cache_max_ttl_seconds))
    if ttl_seconds <= 0:
        return 0
    return min(int(ttl_seconds), max_ttl)


class CacheManager:
    def __init__(self) -> None:
        self._redis: Redis | None = None
        self._memory: dict[str, tuple[float, str]] = {}
        self._versions: dict[str, int] = {}
        self._inflight: dict[str, asyncio.Future[Any]] = {}
        self._lock = asyncio.Lock()
        self._reaper_tasks: dict[asyncio.AbstractEventLoop, asyncio.Task[None]] = {}
        self._local_subscribers: dict[str, set[asyncio.Queue[str]]] = {}

    async def init(self) -> None:
        url = get_settings().redis_url.strip()
        if not url:
            self._redis = None
        else:
            try:
                client = Redis.from_url(url, decode_responses=True, socket_timeout=1.5)
                await client.ping()
                self._redis = client
                logger.info("Connected Redis cache")
            except Exception as exc:
                logger.warning("Redis unavailable (%s); falling back to in-memory cache", exc)
                self._redis = None

        loop = asyncio.get_running_loop()
        if loop not in self._reaper_tasks:
            self._reaper_tasks[loop] = asyncio.create_task(self._reaper_loop())

    async def close(self) -> None:
        loop = asyncio.get_running_loop()
        task = self._reaper_tasks.pop(loop, None)
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if self._redis is not None and not self._reaper_tasks:
            try:
                await self._redis.aclose()
            except Exception:
                pass
            self._redis = None

    async def _reaper_loop(self) -> None:
        """Periodically free expired cache entries so idle memory stays bounded."""
        try:
            while True:
                await asyncio.sleep(15)
                self.purge_expired()
        except asyncio.CancelledError:
            raise

    def purge_expired(self) -> int:
        now = time.monotonic()
        expired = [k for k, (exp, _) in self._memory.items() if exp <= now]
        for k in expired:
            self._memory.pop(k, None)
        return len(expired)

    @property
    def has_redis(self) -> bool:
        return self._redis is not None

    def _mem_get(self, key: str) -> str | None:
        entry = self._memory.get(key)
        if entry is None:
            return None
        expires_at, raw = entry
        if expires_at <= time.monotonic():
            self._memory.pop(key, None)
            return None
        return raw

    def _mem_set(self, key: str, raw: str, ttl_seconds: int) -> None:
        ttl = _clamp_ttl(ttl_seconds)
        if ttl <= 0:
            return
        if len(self._memory) > 10_000:
            self.purge_expired()
            if len(self._memory) > 10_000:
                self._memory.clear()
        self._memory[key] = (time.monotonic() + ttl, raw)

    async def get_json(self, key: str) -> Any | None:
        if self._redis is not None:
            try:
                raw = await self._redis.get(key)
                return json.loads(raw) if raw is not None else None
            except Exception as exc:
                logger.debug("Redis get failed for %s: %s", key, exc)

        raw = self._mem_get(key)
        return json.loads(raw) if raw is not None else None

    async def set_json(self, key: str, value: Any, ttl_seconds: int) -> None:
        ttl = _clamp_ttl(ttl_seconds)
        if ttl <= 0:
            return
        raw = json.dumps(value, default=str)
        if self._redis is not None:
            try:
                await self._redis.set(key, raw, ex=ttl)
                return
            except Exception as exc:
                logger.debug("Redis set failed for %s: %s", key, exc)
        self._mem_set(key, raw, ttl)

    async def delete(self, *keys: str) -> None:
        if not keys:
            return
        for key in keys:
            self._memory.pop(key, None)
        if self._redis is not None:
            try:
                await self._redis.delete(*keys)
            except Exception as exc:
                logger.debug("Redis delete failed: %s", exc)

    async def get_version(self, namespace: str) -> int:
        vkey = f"ver:{namespace}"
        ttl = _clamp_ttl(get_settings().cache_max_ttl_seconds)
        if self._redis is not None:
            try:
                val = await self._redis.get(vkey)
                if val is None:
                    await self._redis.set(vkey, 1, ex=ttl, nx=True)
                    return 1
                return int(val)
            except Exception as exc:
                logger.debug("Redis version get failed for %s: %s", namespace, exc)
        return self._versions.get(namespace, 1)

    async def bump_version(self, namespace: str) -> int:
        vkey = f"ver:{namespace}"
        ttl = _clamp_ttl(get_settings().cache_max_ttl_seconds)
        if self._redis is not None:
            try:
                nxt = int(await self._redis.incr(vkey))
                await self._redis.expire(vkey, ttl)
                return nxt
            except Exception as exc:
                logger.debug("Redis version bump failed for %s: %s", namespace, exc)
        nxt = self._versions.get(namespace, 1) + 1
        self._versions[namespace] = nxt
        return nxt

    async def coalesce(
        self,
        key: str,
        loader: Callable[[], Awaitable[Any]],
        ttl_seconds: int,
    ) -> Any:
        """Cache-aside with singleflight request coalescing for concurrent misses."""
        ttl = _clamp_ttl(ttl_seconds)
        ns = cache_namespace(key)
        cached = await self.get_json(key)
        if cached is not None:
            cache_hits_total.labels(namespace=ns).inc()
            return cached

        async with self._lock:
            cached = await self.get_json(key)
            if cached is not None:
                cache_hits_total.labels(namespace=ns).inc()
                return cached
            existing = self._inflight.get(key)
            if existing is None:
                loop = asyncio.get_running_loop()
                future: asyncio.Future[Any] = loop.create_future()
                self._inflight[key] = future
                is_owner = True
            else:
                future = existing
                is_owner = False

        if not is_owner:
            cache_coalesced_total.labels(namespace=ns).inc()
            return await asyncio.shield(future)

        cache_misses_total.labels(namespace=ns).inc()

        try:
            value = await loader()
            await self.set_json(key, value, ttl)
            if not future.done():
                future.set_result(value)
            return value
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
            raise
        finally:
            async with self._lock:
                if self._inflight.get(key) is future:
                    self._inflight.pop(key, None)

    async def publish(self, channel: str, payload: dict[str, Any]) -> bool:
        encoded = json.dumps(payload, default=str)
        if self._redis is not None:
            try:
                await self._redis.publish(channel, encoded)
                return True
            except Exception as exc:
                logger.debug("Redis publish failed on %s: %s", channel, exc)
        for queue in tuple(self._local_subscribers.get(channel, ())):
            try:
                queue.put_nowait(encoded)
            except asyncio.QueueFull:
                pass
        return bool(self._local_subscribers.get(channel))

    async def publish_notification(self, user_id: str) -> None:
        await self.publish(f"notif:stream:{user_id}", {"type": "refresh", "userId": user_id})

    @asynccontextmanager
    async def subscribe_notifications(self, user_id: str) -> AsyncIterator[asyncio.Queue[str]]:
        channel = f"notif:stream:{user_id}"
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        self._local_subscribers.setdefault(channel, set()).add(queue)
        pubsub_client = self.create_pubsub_client()
        listener_task: asyncio.Task[None] | None = None

        async def _forward_redis(client: Redis) -> None:
            pubsub = client.pubsub()
            await pubsub.subscribe(channel)
            try:
                async for msg in pubsub.listen():
                    if msg.get("type") == "message":
                        try:
                            queue.put_nowait(str(msg["data"]))
                        except asyncio.QueueFull:
                            pass
            except asyncio.CancelledError:
                raise
            finally:
                try:
                    await pubsub.close()
                except Exception:
                    pass

        if pubsub_client is not None:
            listener_task = asyncio.create_task(_forward_redis(pubsub_client))

        sse_active_subscribers.inc()
        try:
            yield queue
        finally:
            sse_active_subscribers.dec()
            if listener_task is not None:
                listener_task.cancel()
                try:
                    await listener_task
                except asyncio.CancelledError:
                    pass
            if pubsub_client is not None:
                try:
                    await pubsub_client.aclose()
                except Exception:
                    pass
            subs = self._local_subscribers.get(channel)
            if subs is not None:
                subs.discard(queue)
                if not subs:
                    self._local_subscribers.pop(channel, None)

    def create_pubsub_client(self) -> Redis | None:
        url = get_settings().redis_url.strip()
        if not url or self._redis is None:
            return None
        return Redis.from_url(url, decode_responses=True)

    async def clear(self) -> None:
        """Clear local in-memory cache (used between tests)."""
        self._memory.clear()
        self._versions.clear()
        self._inflight.clear()


cache = CacheManager()
