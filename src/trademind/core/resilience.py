"""Phase 20.4: Controlled Retry Policy, Rate-Limit Throttling, and Resilient Provider Calls."""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TypeVar

from pydantic import BaseModel, Field

from trademind.core.exceptions import (
    BrokerAdapterError,
    ConfigurationError,
    LiveExecutionUnauthorizedError,
    OrderValidationError,
)
from trademind.execution.reliability import CircuitBreakerState, ProviderCircuitBreaker

_T = TypeVar("_T")


class RetryPolicy(BaseModel):
    """Exponential backoff with jitter and non-retryable error classification."""

    max_retries: int = Field(default=3, ge=0, le=10)
    base_delay_seconds: float = Field(default=0.25, ge=0.0, le=30.0)
    max_delay_seconds: float = Field(default=10.0, ge=0.0, le=120.0)
    jitter_ratio: float = Field(default=0.2, ge=0.0, le=1.0)
    seed: int | None = None

    def compute_delay(self, attempt: int) -> float:
        """Compute exponential delay for 0-based retry `attempt`."""
        raw = float(min(self.max_delay_seconds, self.base_delay_seconds * (2**attempt)))
        if self.jitter_ratio <= 0 or raw <= 0:
            return raw
        rng = random.Random(self.seed + attempt) if self.seed is not None else random.Random()
        jitter = raw * self.jitter_ratio * rng.uniform(-1.0, 1.0)
        return float(max(0.0, raw + jitter))


class ProviderQuotaState(BaseModel):
    """Per-provider throttling and rate-limit tracking."""

    provider: str
    requests_made: int = 0
    rate_limit_hits: int = 0
    remaining_quota: int | None = None
    blocked_until: datetime | None = None


class RateLimiter:
    """Thread-safe per-provider request throttler and quota tracker."""

    def __init__(self, *, min_interval_seconds: float = 0.0) -> None:
        self._min_interval = max(0.0, min_interval_seconds)
        self._lock = threading.Lock()
        self._last_call: dict[str, float] = {}
        self._quotas: dict[str, ProviderQuotaState] = {}

    def get_quota(self, provider: str) -> ProviderQuotaState:
        key = provider.strip().lower()
        with self._lock:
            if key not in self._quotas:
                self._quotas[key] = ProviderQuotaState(provider=key)
            return self._quotas[key]

    def record_rate_limit(
        self,
        provider: str,
        *,
        retry_after_seconds: float = 1.0,
        now: datetime | None = None,
    ) -> ProviderQuotaState:
        key = provider.strip().lower()
        ref = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        with self._lock:
            cur = self._quotas.get(key, ProviderQuotaState(provider=key))
            updated = cur.model_copy(
                update={
                    "rate_limit_hits": cur.rate_limit_hits + 1,
                    "blocked_until": ref + timedelta(seconds=max(0.0, retry_after_seconds)),
                }
            )
            self._quotas[key] = updated
            return updated

    def acquire(
        self,
        provider: str,
        *,
        sleep_fn: Callable[[float], None] = time.sleep,
        now: datetime | None = None,
    ) -> None:
        key = provider.strip().lower()
        ref = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        with self._lock:
            st = self._quotas.get(key, ProviderQuotaState(provider=key))
            if st.blocked_until is not None and ref < st.blocked_until:
                wait_s = (st.blocked_until - ref).total_seconds()
                if wait_s > 0:
                    sleep_fn(wait_s)
            mono_now = time.monotonic()
            last = self._last_call.get(key)
            if last is not None and self._min_interval > 0:
                elapsed = mono_now - last
                if elapsed < self._min_interval:
                    sleep_fn(self._min_interval - elapsed)
            self._last_call[key] = time.monotonic()
            self._quotas[key] = st.model_copy(
                update={
                    "requests_made": st.requests_made + 1,
                    "remaining_quota": (
                        max(0, st.remaining_quota - 1) if st.remaining_quota is not None else None
                    ),
                }
            )


class NonRetryableProviderError(BrokerAdapterError):
    """Raised on authentication/permission/validation errors that must not be retried."""


def is_retryable_exception(exc: Exception) -> bool:
    """Return False for auth, validation, and configuration errors."""
    if isinstance(
        exc,
        (
            ConfigurationError,
            OrderValidationError,
            LiveExecutionUnauthorizedError,
            NonRetryableProviderError,
            ValueError,
        ),
    ):
        return False
    msg = str(exc).lower()
    return not any(
        tok in msg for tok in ("unauthorized", "invalid api key", "forbidden", "401", "403")
    )


class ResilientProviderExecutor:
    """Combines RateLimiter, ProviderCircuitBreaker (with cooldown), and RetryPolicy."""

    def __init__(
        self,
        *,
        retry_policy: RetryPolicy | None = None,
        rate_limiter: RateLimiter | None = None,
        circuit_breaker: ProviderCircuitBreaker | None = None,
        circuit_cooldown_seconds: float = 30.0,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.retry_policy = retry_policy or RetryPolicy()
        self.rate_limiter = rate_limiter or RateLimiter()
        self.circuit_breaker = circuit_breaker or ProviderCircuitBreaker(failure_threshold=3)
        self.circuit_cooldown_seconds = max(0.0, circuit_cooldown_seconds)
        self._sleep = sleep_fn

    def execute(
        self,
        provider: str,
        fn: Callable[[], _T],
        *,
        now: datetime | None = None,
    ) -> _T:
        """Execute `fn` under rate limiting, circuit-breaker cooldown, and bounded retries."""
        ref = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        st = self.circuit_breaker.get_status(provider)
        if st.state == CircuitBreakerState.OPEN:
            if (
                st.opened_at is not None
                and (ref - st.opened_at).total_seconds() >= self.circuit_cooldown_seconds
            ):
                # Allow controlled half-open probe
                st.state = CircuitBreakerState.HALF_OPEN
            else:
                self.circuit_breaker.ensure_closed(provider)

        last_exc: Exception | None = None
        for attempt in range(self.retry_policy.max_retries + 1):
            self.rate_limiter.acquire(provider, sleep_fn=self._sleep, now=ref)
            try:
                result = fn()
                self.circuit_breaker.record_success(provider, now=ref)
                return result
            except Exception as exc:
                last_exc = exc
                if not is_retryable_exception(exc):
                    self.circuit_breaker.record_failure(provider, str(exc), now=ref)
                    raise
                if "rate limit" in str(exc).lower() or "429" in str(exc):
                    delay = self.retry_policy.compute_delay(attempt)
                    self.rate_limiter.record_rate_limit(
                        provider, retry_after_seconds=delay, now=ref
                    )
                if attempt < self.retry_policy.max_retries:
                    delay = self.retry_policy.compute_delay(attempt)
                    if delay > 0:
                        self._sleep(delay)

        assert last_exc is not None
        self.circuit_breaker.record_failure(provider, str(last_exc), now=ref)
        raise last_exc
