"""Full-system integration and failure tests for Phase 13.6 Monitoring & Operations."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.config import LoggingSettings, Settings
from trademind.core.exceptions import ConfigurationError
from trademind.core.logging import configure_logging
from trademind.core.models import (
    AssetClass,
    EconomicEvent,
    EventImpact,
    OHLCVBar,
    Timeframe,
)
from trademind.execution.monitoring import (
    MonitoringScheduler,
    ProviderHealthStatus,
    ProviderHealthTracker,
    WatchlistItem,
)
from trademind.intelligence.news.schemas import RawNewsArticle


def _oscillating_up_bars(
    symbol: str, timeframe: Timeframe, count: int, end: datetime
) -> list[OHLCVBar]:
    step = timedelta(hours=1) if timeframe == Timeframe.H1 else timedelta(hours=4)
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    start = end - step * count
    bars: list[OHLCVBar] = []
    for i in range(count):
        c = 100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0
        bars.append(
            OHLCVBar(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=start + step * i,
                open=round(c * 0.998, 4),
                high=round(c * 1.005, 4),
                low=round(c * 0.995, 4),
                close=round(c, 4),
                volume=2000.0,
            )
        )
    return bars


@pytest.mark.unit
def test_full_15_step_scheduler_lifecycle_and_restart_recovery(tmp_path: Path) -> None:
    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)

    class StubMarketAdapter:
        provider_name = "binance"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 60):
            return _oscillating_up_bars(symbol, timeframe, 45, now)

    def fetch_news() -> list[RawNewsArticle]:
        return [
            RawNewsArticle(
                provider="finnhub_news",
                external_id="n-btc-1",
                headline="Bitcoin institutional ETF inflows surge",
                publisher="Reuters",
                url="https://example.com/btc-etf",
                published_at=now - timedelta(hours=1),
                raw_symbols=["BTC"],
                raw_category="crypto",
            )
        ]

    def fetch_cal() -> list[EconomicEvent]:
        return [
            EconomicEvent(
                id="cal-1",
                title="US Retail Sales",
                country="US",
                currency="USD",
                scheduled_at=now + timedelta(hours=6),
                impact=EventImpact.MEDIUM,
            )
        ]

    settings = Settings()
    settings.monitoring.state_dir = str(tmp_path)
    settings.monitoring.paper_execution_enabled = True
    settings.monitoring.max_candle_age_seconds = 7200

    wl = [
        WatchlistItem(
            symbol="BTCUSDT",
            asset_class=AssetClass.CRYPTO,
            timeframes=[Timeframe.H1],
            provider="binance",
        )
    ]

    sched = MonitoringScheduler(
        market_adapter=StubMarketAdapter(),
        settings=settings,
        news_fetcher=fetch_news,
        calendar_fetcher=fetch_cal,
    )
    reports = sched.run_forever(wl, interval_seconds=1, max_cycles=1, now=now)
    assert len(reports) == 1
    rep = reports[0]
    assert rep.market_data["instruments_checked"] == 1
    assert rep.news_and_calendar["articles_retrieved"] == 1
    assert rep.paper_execution["orders_filled"] == 1
    assert rep.paper_execution["open_positions"] == 1
    assert (tmp_path / "operational_report.json").is_file()
    assert (tmp_path / "provider_health.json").is_file()
    assert (tmp_path / "scheduler_state.json").is_file()

    # Restart recovery: load new scheduler from same state_dir -> preserves state
    sched2 = MonitoringScheduler(market_adapter=StubMarketAdapter(), settings=settings)
    assert sched2._runner.paper.portfolio_report().open_positions_count == 1
    assert MonitoringScheduler.load_status(tmp_path).cycles_completed == 1

    # Case B: NO_TRADE / ranging bars do NOT execute paper orders
    class RangingMarketAdapter:
        provider_name = "binance"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 60):
            step = timedelta(hours=1) if timeframe == Timeframe.H1 else timedelta(hours=4)
            start = now - step * 45
            return [
                OHLCVBar(
                    symbol=symbol,
                    timeframe=timeframe,
                    timestamp=start + step * i,
                    open=100.0,
                    high=100.3,
                    low=99.7,
                    close=100.0 + (i % 2) * 0.1,
                    volume=1000.0,
                )
                for i in range(45)
            ]

    no_trade_dir = tmp_path / "no_trade"
    settings_nt = Settings()
    settings_nt.monitoring.state_dir = str(no_trade_dir)
    settings_nt.monitoring.paper_execution_enabled = True
    settings_nt.monitoring.max_candle_age_seconds = 7200
    sched_nt = MonitoringScheduler(market_adapter=RangingMarketAdapter(), settings=settings_nt)
    rep_nt = sched_nt.run_cycle(wl, now=now)
    assert rep_nt.paper_execution["orders_filled"] == 0
    assert rep_nt.performance.rejected_signals == 1
    assert rep_nt.intelligence["no_trade_explanations"]


@pytest.mark.unit
def test_scheduler_failure_isolation_provider_health_and_stop(tmp_path: Path) -> None:
    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)

    class FailingAdapter:
        provider_name = "binance"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 60):
            raise RuntimeError("Simulated exchange outage")

    def failing_news():
        raise RuntimeError("News API timeout")

    def failing_cal():
        raise RuntimeError("Calendar API 503")

    settings = Settings()
    settings.monitoring.state_dir = str(tmp_path)
    wl = [
        WatchlistItem(
            symbol="BTCUSDT",
            asset_class=AssetClass.CRYPTO,
            timeframes=[Timeframe.H1],
            provider="binance",
        )
    ]

    sched = MonitoringScheduler(
        market_adapter=FailingAdapter(),
        settings=settings,
        news_fetcher=failing_news,
        calendar_fetcher=failing_cal,
    )
    # Failing providers do not crash the scheduler cycle
    rep = sched.run_cycle(wl, now=now)
    assert len(rep.system_health["errors"]) >= 3

    # External stop request during cycle 1 stops run_forever before cycle 2
    def stop_during_cycle() -> list[RawNewsArticle]:
        MonitoringScheduler.request_stop(tmp_path)
        return []

    sched._news_fetcher = stop_during_cycle
    stopped_reports = sched.run_forever(wl, interval_seconds=1, max_cycles=5)
    assert len(stopped_reports) == 1

    # Invalid watchlist entry rejected before scheduling
    bad_wl = WatchlistItem(symbol="BTC", asset_class=AssetClass.CRYPTO, provider="binance")
    with pytest.raises(ConfigurationError, match="Incompatible watchlist"):
        bad_wl.validate_compatibility()

    # Provider health transitions: CONNECTED -> DEGRADED -> DISCONNECTED
    health = ProviderHealthTracker(tmp_path / "ph.json")
    health.record_success("binance", latency_ms=42.0, capabilities=["crypto"])
    assert health.list_states()[0].status == ProviderHealthStatus.CONNECTED
    health.record_failure("binance", error="err1")
    assert health.list_states()[0].status == ProviderHealthStatus.DEGRADED
    health.record_failure("binance", error="err2", rate_limited=True)
    health.record_failure("binance", error="err3")
    st = health.list_states()[0]
    assert st.status == ProviderHealthStatus.DISCONNECTED
    assert st.rate_limit_events == 1


@pytest.mark.unit
def test_rotating_file_logging_redacts_secrets(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "trademind.log"
    cfg = LoggingSettings(level="INFO", format="json", redact_secrets=True, file_path=str(log_file))
    logger = configure_logging(cfg, secrets=["SUPER_SECRET_KEY_123"])
    logger.info("Connecting with key SUPER_SECRET_KEY_123")
    for h in logger.handlers:
        h.flush()
        h.close()
    text = log_file.read_text(encoding="utf-8")
    assert "SUPER_SECRET_KEY_123" not in text
    assert "***REDACTED***" in text
