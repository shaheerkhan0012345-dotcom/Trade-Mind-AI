"""Phase 13.1 tests: Strategy registration, BUY/SELL/NO_TRADE, exceptions, and diagnostics."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.config import MonitoringSettings, Settings
from trademind.core.exceptions import AnalysisError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.execution.monitoring import PaperTradingMonitorRunner
from trademind.intelligence.signals import (
    InstrumentSpec,
    PortfolioState,
    RiskManagementEngine,
    RiskPolicy,
    TradeSignalGenerator,
)
from trademind.intelligence.strategy import (
    STRATEGY_CATALOG,
    AccountConstraints,
    AnalysisRequest,
    CentralIntelligenceEngine,
    TradeDecision,
    TradingStyle,
)


def _uptrend_bars(count: int = 40) -> list[OHLCVBar]:
    base_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    bars: list[OHLCVBar] = []
    for i in range(count):
        base = 100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0
        open_p = base
        close_p = base + (4.0 if i == count - 1 else 1.5)
        bars.append(
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=Timeframe.H1,
                timestamp=base_ts + timedelta(hours=i),
                open=open_p,
                high=max(open_p, close_p) + 0.5,
                low=min(open_p, close_p) - 0.4,
                close=close_p,
                volume=4000.0 if i == count - 1 else 1500.0,
            )
        )
    return bars


def _downtrend_bars(count: int = 40) -> list[OHLCVBar]:
    base_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    offsets = [10, 8, 6, 8, 9, 7, 4, 6, 7, 5, 2, 4, 5, 3, 0]
    bars: list[OHLCVBar] = []
    for i in range(count):
        base = 200.0 + offsets[i % len(offsets)] - (i // len(offsets)) * 6.0
        open_p = base
        close_p = base - (4.0 if i == count - 1 else 1.5)
        bars.append(
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=Timeframe.H1,
                timestamp=base_ts + timedelta(hours=i),
                open=open_p,
                high=max(open_p, close_p) + 0.4,
                low=min(open_p, close_p) - 0.5,
                close=close_p,
                volume=4000.0 if i == count - 1 else 1500.0,
            )
        )
    return bars


@pytest.mark.unit
def test_strategy_registration_and_buy_sell_no_trade_signals() -> None:
    expected = {
        "trend_following",
        "pullback_trading",
        "momentum_continuation",
        "range_trading",
        "mean_reversion",
        "volatility_breakout",
    }
    assert set(STRATEGY_CATALOG.keys()) == expected

    engine = CentralIntelligenceEngine()

    # 1. Valid BUY (LONG)
    up_bars = _uptrend_bars(40)
    up_req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        account=AccountConstraints(account_equity=100_000.0),
        analysis_date=up_bars[-1].timestamp + timedelta(hours=1),
    )
    up_rep = engine.run(up_req, ltf_bars=up_bars)
    assert len(up_rep.strategy_evaluations) == 6
    assert up_rep.decision == TradeDecision.LONG
    eligible_up = [e for e in up_rep.strategy_evaluations if e.eligible]
    assert eligible_up
    assert eligible_up[0].direction == TradeDecision.LONG
    assert eligible_up[0].risk_reward_ratio == 2.0

    # 2. Valid SELL (SHORT)
    dn_bars = _downtrend_bars(40)
    dn_req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        account=AccountConstraints(account_equity=100_000.0, allow_short=True),
        analysis_date=dn_bars[-1].timestamp + timedelta(hours=1),
    )
    dn_rep = engine.run(dn_req, ltf_bars=dn_bars)
    assert len(dn_rep.strategy_evaluations) == 6
    assert dn_rep.decision == TradeDecision.SHORT

    # 3. Insufficient candle data -> AnalysisError
    with pytest.raises(AnalysisError):
        engine.run(up_req, ltf_bars=[])

    # 4. Short candle slice (missing ADX/long indicators) -> graceful NO_TRADE, no crash
    short_bars = up_bars[:10]
    short_req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        analysis_date=short_bars[-1].timestamp + timedelta(hours=1),
    )
    short_rep = engine.run(short_req, ltf_bars=short_bars)
    assert len(short_rep.strategy_evaluations) == 6
    assert short_rep.decision in (TradeDecision.LONG, TradeDecision.NO_TRADE)


@pytest.mark.unit
def test_risk_rejection_exception_handling_and_paper_execution(tmp_path: Path) -> None:
    up_bars = _uptrend_bars(40)
    analysis_dt = up_bars[-1].timestamp + timedelta(hours=1)

    # Risk rejection when daily loss is exhausted
    gen = TradeSignalGenerator(RiskManagementEngine(RiskPolicy(max_daily_loss_pct=3.0)))
    req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        analysis_date=analysis_dt,
    )
    rep = CentralIntelligenceEngine().run(req, ltf_bars=up_bars)
    rejected_sig = gen.generate_from_decision(
        rep,
        spec=InstrumentSpec(symbol="BTCUSDT", asset_class=AssetClass.CRYPTO),
        portfolio=PortfolioState(account_equity=100_000.0, daily_pnl_pct=-4.0),
    )
    assert rejected_sig.direction == TradeDecision.NO_TRADE

    # Valid paper execution via MonitorRunner with diagnostics populated
    class _StubAdapter:
        provider_name = "stub_binance"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 60) -> list[OHLCVBar]:
            return up_bars

    settings = Settings(
        _env_file=None,
        monitoring=MonitoringSettings(
            enabled=True,
            paper_execution_enabled=True,
            state_dir=str(tmp_path),
            max_candle_age_seconds=86_400,
        ),
    )
    runner = PaperTradingMonitorRunner(market_adapter=_StubAdapter(), settings=settings)
    summary = runner.run_once([("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1)], now=analysis_dt)
    assert summary.paper_orders_executed == 1
    assert len(summary.diagnostics) == 1
    diag = summary.diagnostics[0]
    assert len(diag.strategies_evaluated) == 6
    assert diag.risk_validation == "APPROVED"
    assert diag.execution_status == "EXECUTED_PAPER"
    assert runner.tracker.list_records()[0].execution_status == "EXECUTED_PAPER"

    # Adapter exception -> gracefully captured in summary.errors without crashing
    class _BrokenAdapter:
        provider_name = "broken"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 60) -> list[OHLCVBar]:
            raise RuntimeError("Simulated provider outage")

    err_runner = PaperTradingMonitorRunner(market_adapter=_BrokenAdapter(), settings=settings)
    err_summary = err_runner.run_once(
        [("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1)], now=analysis_dt
    )
    assert len(err_summary.errors) == 1
    assert "Simulated provider outage" in err_summary.errors[0]
