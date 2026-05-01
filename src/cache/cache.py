"""
cache.py — Two-Level Caching System
=====================================
L1: functools.lru_cache (sub-microsecond, process-local)
L2: MemoryCache — thread-safe LRU+TTL dict (shared within process)

The AbstractCache interface allows dropping in a Redis backend
(RedisCache) with zero changes to service code.
"""

import functools
import threading
import time
from abc import ABC, abstractmethod
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Optional

from src.core.config import settings
from src.monitoring.logger import get_logger
from src.monitoring.metrics import MetricsRegistry

logger = get_logger(__name__)
metrics = MetricsRegistry.instance()


class AbstractCache(ABC):
    @abstractmethod
    def get(self, key: str) -> Optional[Any]: ...
    @abstractmethod
    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None: ...
    @abstractmethod
    def delete(self, key: str) -> None: ...
    @abstractmethod
    def clear(self) -> None: ...
    @abstractmethod
    def stats(self) -> dict: ...


@dataclass
class _Entry:
    value: Any
    expires_at: Optional[float]


class MemoryCache(AbstractCache):
    """Thread-safe LRU cache with per-entry TTL."""

    def __init__(self, max_size: int = 1000, default_ttl: int = 300) -> None:
        self._max = max_size
        self._ttl = default_ttl
        self._store: OrderedDict[str, _Entry] = OrderedDict()
        self._lock = threading.RLock()
        self._hits = self._misses = 0

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                metrics.counter("cache.miss").inc()
                return None
            if entry.expires_at and time.monotonic() > entry.expires_at:
                del self._store[key]
                self._misses += 1
                metrics.counter("cache.expired").inc()
                return None
            self._store.move_to_end(key)
            self._hits += 1
            metrics.counter("cache.hit").inc()
            return entry.value

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        exp = time.monotonic() + (ttl if ttl is not None else self._ttl)
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = _Entry(value=value, expires_at=exp)
            while len(self._store) > self._max:
                evicted, _ = self._store.popitem(last=False)
                metrics.counter("cache.eviction").inc()

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def stats(self) -> dict:
        with self._lock:
            total = self._hits + self._misses
            return {
                "backend": "memory",
                "size": len(self._store),
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate": round(self._hits / total, 4) if total else 0.0,
            }


class NullCache(AbstractCache):
    """No-op cache for testing."""
    def get(self, key): return None
    def set(self, key, value, ttl=None): pass
    def delete(self, key): pass
    def clear(self): pass
    def stats(self): return {"backend": "null"}


class CacheManager:
    """Unified cache facade used by service layer."""

    def __init__(self, backend: AbstractCache) -> None:
        self._b = backend

    def get(self, key: str) -> Optional[Any]:
        return self._b.get(key)

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        self._b.set(key, value, ttl)

    def invalidate(self, key: str) -> None:
        self._b.delete(key)
        logger.debug("cache_invalidated", extra={"cache_key": key})

    def invalidate_prefix(self, prefix: str) -> None:
        if isinstance(self._b, MemoryCache):
            with self._b._lock:
                keys = [k for k in self._b._store if k.startswith(prefix)]
            for k in keys:
                self._b.delete(k)
            logger.info("cache_prefix_invalidated",
                        extra={"prefix": prefix, "count": len(keys)})

    def stats(self) -> dict:
        return self._b.stats()


# ── Module-level shared cache instance ───────────────────────────────────────
_cache = CacheManager(
    MemoryCache(max_size=settings.CACHE_MAX_SIZE, default_ttl=settings.CACHE_TTL_SECONDS)
)


def get_cache() -> CacheManager:
    """FastAPI dependency / module-level accessor."""
    return _cache
