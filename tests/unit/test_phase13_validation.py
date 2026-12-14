"""Unit tests for Phase 13: Normalization, Capabilities, Paper Orders, Tracking, Monitor, Doctor."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from trademind.cli import DoctorStatus, run_doctor
from trademind.cli import main as cli_main
from trademind.core.config import MonitoringSettings, Settings
from trademind.core.exceptions import MarketDataError, PaperTradingError
from trademind.core.models import (
    AssetClass,
    OHLCVBar,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    Timeframe,
)
from trademind.execution.monitoring import PaperTradingMonitorRunner
from trademind.execution.paper import PaperTradingEngine
from trademind.execution.tracking import (
    PerformanceAnalyticsEngine,
    ResultCategory,
    SignalOutcome,
    SignalTracker,
)
from trademind.intelligence.market_data import (
    BinanceAdapter,
    DataQualityTier,
    MarketDataNormalizer,
    assert_provider_supports,
)
from trademind.intelligence.signals import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy import TradeDecision, TradingStyle


@pytest.mark.unit
def test_provider_capabilities_and_normalizer() -> None:
    caps = assert_provider_supports("binance", AssetClass.CRYPTO, Timeframe.H1)
    assert caps.supports_public_free_access is True

    with pytest.raises(MarketDataError, match="does not support asset class"):
        assert_provider_supports("binance", AssetClass.EQUITY, Timeframe.D1)

    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    raw = [
        OHLCVBar(
            symbol="BTC/USDT",
            timeframe=Timeframe.H1,
            timestamp=now - timedelta(hours=1),
            open=100,
            high=102,
            low=99,
            close=101,
            volume=50,
        ),
        # Out-of-order + duplicate timestamp
        OHLCVBar(
            symbol="BTC/USDT",
            timeframe=Timeframe.H1,
            timestamp=now - timedelta(hours=2),
            open=98,
            high=101,
            low=97,
            close=100,
            volume=40,
        ),
        OHLCVBar(
            symbol="BTC/USDT",
            timeframe=Timeframe.H1,
            timestamp=now - timedelta(hours=1),
            open=100,
            high=102,
            low=99,
            close=101,
            volume=50,
        ),
    ]

    norm = MarketDataNormalizer()
    res = norm.normalize(raw, asset_class=AssetClass.CRYPTO, provider="binance", now=now)
    assert res.symbol == "BTCUSDT"
    assert len(res.candles) == 2
    assert res.duplicates_removed == 1
    assert res.out_of_order_detected is True
    assert res.quality_tier == DataQualityTier.FRESH_PARTIAL
    assert 0.5 < res.quality_score < 1.0

    # Stale check
    stale_res = norm.normalize(
        raw,
        asset_class=AssetClass.CRYPTO,
        provider="binance",
        now=now + timedelta(hours=5),
        max_age_seconds=3600,
    )
    assert stale_res.quality_tier == DataQualityTier.STALE

    # Mixed providers rejected
    with pytest.raises(MarketDataError, match="multiple providers"):
        norm.normalize(
            raw,
            asset_class=AssetClass.CRYPTO,
            provider="binance",
            source_providers={"binance", "coingecko"},
        )


@pytest.mark.unit
def test_paper_limit_stop_cancel_partial_reduce_and_persistence(tmp_path: Path) -> None:
    eng = PaperTradingEngine(
        initial_balance=50_000.0, fee_bps_per_side=0.0, slippage_bps_per_side=0.0
    )
    limit_ord = OrderRequest(
        client_order_id="lim-1",
        symbol="AAPL",
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=10.0,
        limit_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
    )
    sub = eng.submit_order(limit_ord)
    assert sub.status == OrderStatus.SUBMITTED
    assert len(eng.list_pending_orders()) == 1

    # Cancel and resubmit
    canc = eng.cancel_order(sub.order_id)
    assert canc.status == OrderStatus.CANCELLED
    eng.submit_order(limit_ord)

    # Bar touches limit 100.0 -> fills
    fills = eng.process_market_bar("AAPL", high=102.0, low=99.5, close=101.0)
    assert len(fills) == 1
    assert fills[0].status == OrderStatus.FILLED

    # Partial reduction
    red = eng.reduce_position("AAPL", 4.0, exit_price=105.0)
    assert red.filled_quantity == 4.0
    assert eng.list_positions()[0].quantity == 6.0

    # Persist & reload
    state_file = tmp_path / "paper_state.json"
    eng.save_state(state_file)
    restored = PaperTradingEngine.load_state(state_file)
    assert restored.list_positions()[0].quantity == 6.0
    assert restored.portfolio_report().closed_trades_count == 1

    with pytest.raises(PaperTradingError):
        restored.reduce_position("AAPL", 100.0)


@pytest.mark.unit
def test_signal_tracker_chronological_and_performance_analytics(tmp_path: Path) -> None:
    now = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
    sig = StructuredTradeSignal(
        signal_id="sig-track-1",
        asset="BTCUSDT",
        exchange_or_provider="binance",
        market_type=AssetClass.CRYPTO,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=100.0,
        stop_loss=95.0,
        take_profit_1=110.0,
        risk_reward=2.0,
        position_size=1.0,
        risk_amount=5.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=8),
        confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )

    tracker = SignalTracker()
    tracker.record_signal(sig, executed_as_paper_trade=True)
    bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=now + timedelta(hours=1),
            open=101.0,
            high=103.0,
            low=99.5,
            close=102.0,
            volume=100.0,
        ),
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=now + timedelta(hours=2),
            open=102.0,
            high=111.0,
            low=101.0,
            close=110.5,
            volume=150.0,
        ),
    ]
    updated = tracker.evaluate_candles("BTCUSDT", bars)
    assert updated[0].entry_reached is True
    assert updated[0].outcome == SignalOutcome.WIN_TP
    assert updated[0].realized_r == 2.0
    assert updated[0].mfe == 11.0

    # Save & reload tracker
    t_path = tmp_path / "tracker.json"
    tracker.save(t_path)
    reloaded = SignalTracker.load(t_path)
    assert reloaded.list_records()[0].outcome == SignalOutcome.WIN_TP

    perf = PerformanceAnalyticsEngine().analyze_paper_performance(
        signals=reloaded.list_records(),
        paper_trades=[],
        initial_balance=100_000.0,
    )
    assert perf.category == ResultCategory.FORWARD_PAPER_TRADING
    assert perf.total_signals == 1
    assert "crypto" in perf.by_asset_class
    assert any("Small sample size" in c for c in perf.statistical_caveats)


@pytest.mark.unit
def test_monitor_runner_and_doctor_offline_cli(tmp_path: Path) -> None:
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v3/klines":
            rows = [
                [
                    int((now - timedelta(hours=35 - i)).timestamp() * 1000),
                    str(100 + i),
                    str(102 + i),
                    str(99.5 + i),
                    str(101.5 + i),
                    "1000",
                ]
                for i in range(35)
            ]
            return httpx.Response(200, json=rows)
        return httpx.Response(404)

    adapter = BinanceAdapter(transport=httpx.MockTransport(handler))
    settings = Settings(
        _env_file=None,
        monitoring=MonitoringSettings(
            enabled=True,
            paper_execution_enabled=True,
            state_dir=str(tmp_path),
            max_candle_age_seconds=7200,
        ),
    )
    runner = PaperTradingMonitorRunner(market_adapter=adapter, settings=settings)
    summary = runner.run_once([("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1)], limit=35, now=now)
    assert summary.instruments_checked == 1
    assert summary.signals_generated == 1
    assert (tmp_path / "paper_state.json").is_file()
    assert (tmp_path / "signal_tracker.json").is_file()
    adapter.close()

    # Doctor offline mode checks
    docs = run_doctor(settings, offline=True)
    assert any(d.provider == "binance" and d.status == DoctorStatus.NOT_TESTED for d in docs)
    assert any(
        d.provider == "alphavantage" and d.status == DoctorStatus.NOT_CONFIGURED for d in docs
    )
    assert cli_main(["doctor", "--offline"]) == 0
    assert cli_main(["performance", "--state-dir", str(tmp_path)]) == 0
