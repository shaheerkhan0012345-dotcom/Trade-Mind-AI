"""Base HTTP market-data adapter with retries, rate-limiting, and freshness checks."""

from __future__ import annotations

import contextlib
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from trademind.core.exceptions import MarketDataError
from trademind.core.logging import get_logger
from trademind.intelligence.market_data.schemas import (
    DataFreshness,
    ProviderAttribution,
    ProviderHealthStatus,
)

logger = get_logger("intelligence.market_data.base")


def normalize_timestamp(value: int | float | str | datetime) -> datetime:
    """Normalize epoch seconds/milliseconds, ISO strings, or datetimes to UTC."""
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, (int, float)):
        # Treat values > 1e11 as epoch milliseconds (e.g., Binance timestamps)
        seconds = value / 1000.0 if abs(value) > 1e11 else float(value)
        return datetime.fromtimestamp(seconds, tz=UTC)
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned.endswith("Z"):
            cleaned = f"{cleaned[:-1]}+00:00"
        try:
            dt = datetime.fromisoformat(cleaned)
        except ValueError:
            # Fallback for YYYY-MM-DD HH:MM:SS formats
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(cleaned, fmt)
                    break
                except ValueError:
                    continue
            else:
                raise MarketDataError(
                    "Unable to parse provider timestamp.",
                    context={"raw_timestamp": value},
                ) from None
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    raise MarketDataError("Unsupported timestamp type.", context={"type": type(value).__name__})


def classify_freshness(
    data_timestamp: datetime,
    *,
    now: datetime | None = None,
    realtime_max_age_seconds: float = 60.0,
    stale_after_seconds: float = 900.0,
    is_delayed_feed: bool = False,
    is_cached: bool = False,
) -> tuple[DataFreshness, float]:
    """Classify data freshness; delayed/cached feeds are never labeled REAL_TIME."""
    ref_now = now or datetime.now(tz=UTC)
    age_seconds = max(0.0, (ref_now - data_timestamp).total_seconds())
    if is_cached:
        return DataFreshness.CACHED, age_seconds
    if is_delayed_feed:
        if age_seconds > stale_after_seconds:
            return DataFreshness.STALE, age_seconds
        return DataFreshness.DELAYED, age_seconds
    if age_seconds <= realtime_max_age_seconds:
        return DataFreshness.REAL_TIME, age_seconds
    if age_seconds <= stale_after_seconds:
        return DataFreshness.DELAYED, age_seconds
    return DataFreshness.STALE, age_seconds


class BaseMarketDataAdapter:
    """Shared HTTP client, validation, rate-limit, retry, and health logic."""

    provider_name: str = "base"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
        min_request_interval_seconds: float = 0.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.min_request_interval_seconds = min_request_interval_seconds
        self._last_request_monotonic: float = 0.0
        self._rate_limit_remaining: int | None = None
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def _validate_symbol(self, symbol: str) -> str:
        cleaned = symbol.strip()
        if not cleaned:
            raise MarketDataError(
                "Symbol must be a non-empty string.",
                context={"provider": self.provider_name},
            )
        return cleaned

    def _validate_limit(self, limit: int, *, min_val: int = 1, max_val: int = 1000) -> int:
        if limit < min_val or limit > max_val:
            raise MarketDataError(
                "Limit out of allowed range.",
                context={
                    "provider": self.provider_name,
                    "limit": limit,
                    "min": min_val,
                    "max": max_val,
                },
            )
        return limit

    def _throttle(self) -> None:
        if self.min_request_interval_seconds <= 0:
            return
        elapsed = time.monotonic() - self._last_request_monotonic
        if elapsed < self.min_request_interval_seconds:
            time.sleep(self.min_request_interval_seconds - elapsed)

    def _default_headers(self) -> dict[str, str]:
        return {"Accept": "application/json"}

    def _update_rate_limit_state(self, response: httpx.Response) -> None:
        for header in ("X-RateLimit-Remaining", "X-MBX-USED-WEIGHT-1M"):
            if header in response.headers:
                with contextlib.suppress(ValueError):
                    self._rate_limit_remaining = int(response.headers[header])

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        client: httpx.Client | None = None,
    ) -> Any:
        target_client = client or self._client
        merged_headers = {**self._default_headers(), **(headers or {})}
        attempt = 0
        last_error: Exception | None = None

        while attempt <= self.max_retries:
            self._throttle()
            self._last_request_monotonic = time.monotonic()
            try:
                response = target_client.request(
                    method,
                    path,
                    params=params,
                    headers=merged_headers,
                )
            except httpx.TimeoutException as exc:
                last_error = exc
                attempt += 1
                if attempt > self.max_retries:
                    raise MarketDataError(
                        "Market data request timed out.",
                        context={"provider": self.provider_name, "path": path},
                    ) from exc
                time.sleep(0.2 * attempt)
                continue
            except httpx.HTTPError as exc:
                last_error = exc
                attempt += 1
                if attempt > self.max_retries:
                    raise MarketDataError(
                        "Market data transport error.",
                        context={"provider": self.provider_name, "path": path},
                    ) from exc
                time.sleep(0.2 * attempt)
                continue

            self._update_rate_limit_state(response)

            if response.status_code in (418, 429) or response.status_code >= 500:
                retry_after = float(response.headers.get("Retry-After", 0.2 * (attempt + 1)))
                attempt += 1
                if attempt > self.max_retries:
                    raise MarketDataError(
                        f"Provider returned HTTP {response.status_code}.",
                        context={
                            "provider": self.provider_name,
                            "path": path,
                            "status_code": response.status_code,
                        },
                    )
                logger.warning(
                    "Retrying %s %s after HTTP %s (attempt %s)",
                    self.provider_name,
                    path,
                    response.status_code,
                    attempt,
                )
                time.sleep(min(retry_after, 2.0))
                continue

            if response.status_code >= 400:
                raise MarketDataError(
                    f"Provider rejected request with HTTP {response.status_code}.",
                    context={
                        "provider": self.provider_name,
                        "path": path,
                        "status_code": response.status_code,
                    },
                )

            try:
                return response.json()
            except ValueError as exc:
                raise MarketDataError(
                    "Provider returned invalid JSON.",
                    context={"provider": self.provider_name, "path": path},
                ) from exc

        raise MarketDataError(
            "Market data request failed after retries.",
            context={"provider": self.provider_name, "path": path},
        ) from last_error

    def _build_attribution(
        self,
        endpoint: str,
        data_timestamp: datetime,
        *,
        is_delayed_feed: bool = False,
        is_cached: bool = False,
        realtime_max_age_seconds: float = 60.0,
        stale_after_seconds: float = 900.0,
    ) -> ProviderAttribution:
        now = datetime.now(tz=UTC)
        freshness, delay = classify_freshness(
            data_timestamp,
            now=now,
            realtime_max_age_seconds=realtime_max_age_seconds,
            stale_after_seconds=stale_after_seconds,
            is_delayed_feed=is_delayed_feed,
            is_cached=is_cached,
        )
        return ProviderAttribution(
            provider=self.provider_name,
            endpoint=endpoint,
            fetched_at=now,
            data_timestamp=data_timestamp,
            freshness=freshness,
            is_delayed=freshness
            in (DataFreshness.DELAYED, DataFreshness.CACHED, DataFreshness.STALE),
            delay_seconds=round(delay, 3),
            rate_limit_remaining=self._rate_limit_remaining,
        )

    def _health_probe(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> ProviderHealthStatus:
        start = time.monotonic()
        checked_at = datetime.now(tz=UTC)
        try:
            self._request_json("GET", path, params=params)
            latency_ms = round((time.monotonic() - start) * 1000.0, 2)
            return ProviderHealthStatus(
                provider=self.provider_name,
                healthy=True,
                latency_ms=latency_ms,
                checked_at=checked_at,
                message="OK",
            )
        except MarketDataError as exc:
            latency_ms = round((time.monotonic() - start) * 1000.0, 2)
            return ProviderHealthStatus(
                provider=self.provider_name,
                healthy=False,
                latency_ms=latency_ms,
                checked_at=checked_at,
                message=str(exc),
            )
