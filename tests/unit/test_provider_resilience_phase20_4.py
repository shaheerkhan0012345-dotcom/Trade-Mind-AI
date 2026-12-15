"""Unit tests for Phase 20.4: Provider Reliability, Monitoring, and Recovery."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.exceptions import BrokerAdapterError, MarketDataError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.core.resilience import (
    NonRetryableProviderError,
    RateLimiter,
    ResilientProviderExecutor,
    RetryPolicy,
)
from trademind.execution.monitoring.scheduler import (
    ProviderHealthStatus,
    ProviderHealthTracker,
    build_operational_health_summary,
)
from trademind.execution.reliability import CircuitBreakerState, ProviderCircuitBreaker
from trademind.intelligence.market_data.fallback import FallbackMarketDataClient
from trademind.intelligence.market_data.normalizer import MarketDataNormalizer


def test_retry_policy_rate_limit_and_circuit_breaker_cooldown() -> None:
    sleeps: list[float] = []
    cb = ProviderCircuitBreaker(failure_threshold=2)
    rl = RateLimiter(min_interval_seconds=0.0)
    executor = ResilientProviderExecutor(
        retry_policy=RetryPolicy(max_retries=2, base_delay_seconds=0.1, jitter_ratio=0.0, seed=42),
        rate_limiter=rl,
        circuit_breaker=cb,
        circuit_cooldown_seconds=30.0,
        sleep_fn=sleeps.append,
    )
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

    # 1. Transient rate-limit recovers on 3rd attempt
    calls = 0

    def flaky_ok() -> str:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise MarketDataError("429 rate limit exceeded")
        return "ok"

    assert executor.execute("binance", flaky_ok, now=now) == "ok"
    assert calls == 3
    assert rl.get_quota("binance").rate_limit_hits == 2
    assert cb.get_status("binance").state == CircuitBreakerState.CLOSED

    # 2. Non-retryable auth error fails immediately without retries
    auth_calls = 0

    def auth_fail() -> str:
        nonlocal auth_calls
        auth_calls += 1
        raise NonRetryableProviderError("401 unauthorized")

    with pytest.raises(NonRetryableProviderError):
        executor.execute("alpaca", auth_fail, now=now)
    assert auth_calls == 1

    # 3. Retry exhaustion trips circuit breaker OPEN -> blocks calls -> recovers after cooldown
    def always_timeout() -> str:
        raise TimeoutError("request timed out")

    with pytest.raises(TimeoutError):
        executor.execute("finnhub", always_timeout, now=now)
    with pytest.raises(TimeoutError):
        executor.execute("finnhub", always_timeout, now=now)
    assert cb.get_status("finnhub").state == CircuitBreakerState.OPEN

    with pytest.raises(BrokerAdapterError):
        executor.execute("finnhub", lambda: "blocked", now=now + timedelta(seconds=5))

    # After cooldown (35s >= 30s), half-open probe succeeds and restores CLOSED
    assert (
        executor.execute("finnhub", lambda: "recovered", now=now + timedelta(seconds=35))
        == "recovered"
    )
    assert cb.get_status("finnhub").state == CircuitBreakerState.CLOSED


class _MockAdapter:
    def __init__(self, name: str, bars: list[OHLCVBar] | None = None, fail: bool = False) -> None:
        self.provider_name = name
        self._bars = bars or []
        self._fail = fail

    def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100) -> list[OHLCVBar]:
        if self._fail:
            raise TimeoutError(f"{self.provider_name} timed out")
        return self._bars


def test_fallback_quality_timeframe_and_price_consistency_gates() -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    good_bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=now - timedelta(hours=2 - i),
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.5,
            volume=1000.0,
        )
        for i in range(2)
    ]
    stale_bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=now - timedelta(hours=48 - i),
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.5,
            volume=1000.0,
        )
        for i in range(2)
    ]
    wrong_tf_bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.D1,
            timestamp=now - timedelta(days=1),
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.5,
            volume=1000.0,
        )
    ]

    # Primary fails -> valid fallback succeeds
    client = FallbackMarketDataClient(
        [_MockAdapter("binance", fail=True), _MockAdapter("coingecko", bars=good_bars)],
        normalizer=MarketDataNormalizer(),
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=2),
    )
    res = client.fetch_ohlcv(
        "BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        expected_reference_price=100.0,
        now=now,
    )
    assert res.fallback_used is True
    assert res.selected_provider == "coingecko"

    # Stale fallback rejected
    stale_client = FallbackMarketDataClient(
        [_MockAdapter("binance", fail=True), _MockAdapter("coingecko", bars=stale_bars)],
        normalizer=MarketDataNormalizer(),
    )
    with pytest.raises(MarketDataError):
        stale_client.fetch_ohlcv(
            "BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1, now=now
        )

    # Incompatible timeframe rejected
    tf_client = FallbackMarketDataClient(
        [_MockAdapter("binance", fail=True), _MockAdapter("coingecko", bars=wrong_tf_bars)],
    )
    with pytest.raises(MarketDataError):
        tf_client.fetch_ohlcv("BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1)

    # Price consistency deviation (> 15%) rejected
    with pytest.raises(MarketDataError):
        FallbackMarketDataClient([_MockAdapter("coingecko", bars=good_bars)]).fetch_ohlcv(
            "BTCUSDT",
            asset_class=AssetClass.CRYPTO,
            timeframe=Timeframe.H1,
            expected_reference_price=200.0,
        )


def test_operational_health_summary_never_marks_unconfigured_healthy(tmp_path: Path) -> None:
    tracker = ProviderHealthTracker(tmp_path / "health.json")
    tracker.record_success("binance", latency_ms=42.5)
    tracker.record_failure("finnhub", error="Missing API key", missing_credentials=True)
    tracker.record_failure("newsapi", error="429 rate limited", rate_limited=True)

    summary = build_operational_health_summary(
        health_tracker=tracker,
        scheduler_status="stopped",
        pending_proposals_count=1,
        pending_orders_count=0,
        reconciliation_status="clean",
        data_freshness={"BTCUSDT": "fresh_verified"},
        open_circuits=["newsapi"],
    )
    assert "finnhub" in summary.unconfigured_providers
    fin_state = next(s for s in summary.provider_statuses if s.provider == "finnhub")
    assert fin_state.status == ProviderHealthStatus.NOT_CONFIGURED
    assert "newsapi" in summary.degraded_or_open_circuits
    assert any("newsapi" in f for f in summary.recent_failures)
