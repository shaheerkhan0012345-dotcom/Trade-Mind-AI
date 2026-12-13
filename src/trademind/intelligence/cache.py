"""Thread-safe TTL cache with explicit freshness and cache-hit metadata."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Generic, TypeVar

from trademind.intelligence.market_data.schemas import DataFreshness, ProviderAttribution

T = TypeVar("T")


@dataclass(frozen=True)
class CacheEntry(Generic[T]):
    """Cached value with creation timestamp and TTL."""

    value: T
    cached_at: datetime
    expires_at_monotonic: float


class TTLCache(Generic[T]):
    """In-memory thread-safe TTL cache that preserves cache provenance."""

    def __init__(self, default_ttl_seconds: float = 60.0) -> None:
        if default_ttl_seconds <= 0:
            raise ValueError("default_ttl_seconds must be > 0")
        self._default_ttl = default_ttl_seconds
        self._store: dict[str, CacheEntry[T]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> CacheEntry[T] | None:
        now_mono = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            if now_mono >= entry.expires_at_monotonic:
                del self._store[key]
                return None
            return entry

    def set(self, key: str, value: T, *, ttl_seconds: float | None = None) -> CacheEntry[T]:
        ttl = ttl_seconds if ttl_seconds is not None else self._default_ttl
        entry = CacheEntry(
            value=value,
            cached_at=datetime.now(tz=UTC),
            expires_at_monotonic=time.monotonic() + ttl,
        )
        with self._lock:
            self._store[key] = entry
        return entry

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def size(self) -> int:
        now_mono = time.monotonic()
        with self._lock:
            expired = [k for k, v in self._store.items() if now_mono >= v.expires_at_monotonic]
            for k in expired:
                del self._store[k]
            return len(self._store)


def mark_attribution_cached(attribution: ProviderAttribution) -> ProviderAttribution:
    """Return a copy of ProviderAttribution explicitly marked CACHED (never REAL_TIME)."""
    now = datetime.now(tz=UTC)
    delay = max(0.0, (now - attribution.data_timestamp).total_seconds())
    return attribution.model_copy(
        update={
            "fetched_at": now,
            "freshness": DataFreshness.CACHED,
            "is_delayed": True,
            "delay_seconds": round(delay, 3),
        }
    )
