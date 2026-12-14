"""Deterministic tests for Phase 13.3 Complete Trading Intelligence Integration."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.config import Settings
from trademind.core.models import (
    AssetClass,
    EconomicEvent,
    EventImpact,
    OHLCVBar,
    Timeframe,
)
from trademind.execution.monitoring.runner import PaperTradingMonitorRunner
from trademind.intelligence.news.schemas import RawNewsArticle
from trademind.intelligence.signals.generator import TradeSignalGenerator
from trademind.intelligence.signals.schemas import InstrumentSpec, PortfolioState
from trademind.intelligence.strategy.catalog import STRATEGY_CATALOG
from trademind.intelligence.strategy.pipeline import CentralIntelligenceEngine
from trademind.intelligence.strategy.schemas import (
    AccountConstraints,
    AnalysisRequest,
    StrategyDefinition,
    TradeDecision,
)
from trademind.intelligence.strategy.selector import StrategyEvaluationEngine


def _make_bars(
    symbol: str,
    timeframe: Timeframe,
    closes: list[float],
    *,
    end: datetime,
    volume: float = 1000.0,
) -> list[OHLCVBar]:
    step = {
        Timeframe.M15: timedelta(minutes=15),
        Timeframe.H1: timedelta(hours=1),
        Timeframe.H4: timedelta(hours=4),
        Timeframe.D1: timedelta(days=1),
    }[timeframe]
    bars: list[OHLCVBar] = []
    start = end - step * len(closes)
    for i, c in enumerate(closes):
        ts = start + step * i
        bars.append(
            OHLCVBar(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=ts,
                open=round(c * 0.999, 4),
                high=round(c * 1.003, 4),
                low=round(c * 0.997, 4),
                close=round(c, 4),
                volume=volume,
            )
        )
    return bars


@pytest.mark.unit
def test_all_six_strategies_registered_and_evaluated() -> None:
    expected = {
        "trend_following",
        "pullback_trading",
        "range_trading",
        "volatility_breakout",
        "momentum_continuation",
        "mean_reversion",
    }
    assert expected.issubset(set(STRATEGY_CATALOG.keys()))

    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    closes = [100.0 + (i % 3) * 0.2 for i in range(60)]
    bars = _make_bars("BTCUSDT", Timeframe.H1, closes, end=now)
    req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        analysis_date=now,
    )
    decision = CentralIntelligenceEngine().run(req, ltf_bars=bars)
    evaluated_names = {ev.strategy.name for ev in decision.strategy_evaluations}
    assert expected.issubset(evaluated_names)
    assert decision.decision == TradeDecision.NO_TRADE


@pytest.mark.unit
def test_strategy_exception_is_caught_and_never_becomes_signal() -> None:
    class BrokenSelector(StrategyEvaluationEngine):
        def _evaluate_single(self, name, strat, report, **kwargs):  # type: ignore[override]
            if name == "trend_following":
                raise RuntimeError("Simulated indicator math failure")
            return super()._evaluate_single(name, strat, report, **kwargs)

    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    bars = _make_bars("BTCUSDT", Timeframe.H1, [100.0 + i * 0.5 for i in range(60)], end=now)
    req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        analysis_date=now,
    )
    engine = CentralIntelligenceEngine(strategy_engine=BrokenSelector())
    decision = engine.run(req, ltf_bars=bars)
    tf_res = next(e for e in decision.strategy_evaluations if e.strategy.name == "trend_following")
    assert tf_res.eligible is False
    assert tf_res.fit_score == 0.0
    assert tf_res.direction == TradeDecision.NO_TRADE
    assert "Strategy evaluation exception" in (tf_res.rejection_reason or "")


@pytest.mark.unit
def test_mtf_conflict_and_irrelevant_news_and_calendar_currency_scoping() -> None:
    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    up_offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    ltf_closes = [
        190.0 + up_offsets[i % len(up_offsets)] + (i // len(up_offsets)) * 6.0 for i in range(45)
    ]
    htf_closes = [
        250.0 - up_offsets[i % len(up_offsets)] - (i // len(up_offsets)) * 6.0 for i in range(45)
    ]
    ltf_bars = _make_bars("GBPJPY", Timeframe.H1, ltf_closes, end=now)
    htf_bars = _make_bars("GBPJPY", Timeframe.H4, htf_closes, end=now)

    unrelated_news = [
        RawNewsArticle(
            provider="finnhub_news",
            external_id="aapl-1",
            headline="Apple announces quarterly dividend increase",
            publisher="Reuters",
            url="https://example.com/aapl-div",
            published_at=now - timedelta(hours=1),
            raw_symbols=["AAPL"],
            raw_category="company",
        )
    ]
    # USD event should NOT trigger blackout on GBPJPY
    usd_event = [
        EconomicEvent(
            id="cpi-usd",
            title="US CPI YoY",
            country="US",
            currency="USD",
            scheduled_at=now + timedelta(minutes=10),
            impact=EventImpact.HIGH,
        )
    ]

    req = AnalysisRequest(
        symbol="GBPJPY",
        market=AssetClass.FOREX,
        timeframe=Timeframe.H1,
        analysis_date=now,
    )
    decision = CentralIntelligenceEngine().run(
        req,
        ltf_bars=ltf_bars,
        htf_bars=htf_bars,
        raw_news=unrelated_news,
        calendar_events=usd_event,
    )
    assert decision.timeframes_analyzed == ["1h", "4h"]
    assert decision.htf_alignment == "conflicting"
    assert decision.mtf_agreement_score == 0.2
    assert decision.news_available is False  # unrelated AAPL article did not pollute GBPJPY
    assert decision.event_blackout_active is False


@pytest.mark.unit
def test_buy_sell_confidence_and_risk_rejection() -> None:
    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    up_closes = [100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0 for i in range(45)]
    down_closes = [300.0 - offsets[i % len(offsets)] - (i // len(offsets)) * 6.0 for i in range(45)]

    up_bars = _make_bars("BTCUSDT", Timeframe.H1, up_closes, end=now, volume=2000.0)
    htf_up_bars = _make_bars("BTCUSDT", Timeframe.H4, up_closes, end=now, volume=2000.0)
    down_bars = _make_bars("BTCUSDT", Timeframe.H1, down_closes, end=now, volume=2000.0)
    htf_down_bars = _make_bars("BTCUSDT", Timeframe.H4, down_closes, end=now, volume=2000.0)

    # Strong uptrend should yield LONG via trend_following
    req_long = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        analysis_date=now,
    )
    dec_long = CentralIntelligenceEngine().run(req_long, ltf_bars=up_bars, htf_bars=htf_up_bars)
    assert dec_long.decision == TradeDecision.LONG

    sig_gen = TradeSignalGenerator()
    sig_ok = sig_gen.generate_from_decision(
        dec_long,
        spec=InstrumentSpec(symbol="BTCUSDT", asset_class=AssetClass.CRYPTO),
        portfolio=PortfolioState(account_equity=100_000.0),
        exchange_or_provider="binance",
        atr_value=dec_long.indicators_calculated.get("atr_14"),
    )
    assert sig_ok.direction == TradeDecision.LONG
    assert sig_ok.position_size > 0
    assert 0.0 < sig_ok.confidence_assessment.score <= 1.0
    assert sig_ok.confidence_assessment.quality_factors["news_relevance"] == 0.0
    assert (
        "NOT a calibrated historical win probability"
        in sig_ok.confidence_assessment.calibration_note
    )

    # Risk rejection: drawdown already at 20% (> max 10%) must force NO_TRADE
    sig_rejected = sig_gen.generate_from_decision(
        dec_long,
        spec=InstrumentSpec(symbol="BTCUSDT", asset_class=AssetClass.CRYPTO),
        portfolio=PortfolioState(account_equity=100_000.0, current_drawdown_pct=20.0),
        exchange_or_provider="binance",
        atr_value=dec_long.indicators_calculated.get("atr_14"),
    )
    assert sig_rejected.direction == TradeDecision.NO_TRADE
    assert sig_rejected.position_size == 0.0

    # Strong downtrend with allow_short=True should yield SHORT
    req_short = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        account=AccountConstraints(allow_short=True),
        analysis_date=now,
    )
    dec_short = CentralIntelligenceEngine().run(
        req_short, ltf_bars=down_bars, htf_bars=htf_down_bars
    )
    assert dec_short.decision == TradeDecision.SHORT


@pytest.mark.unit
def test_monitor_runner_mtf_and_duplicate_signal_guard(tmp_path: Path) -> None:
    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    up_closes = [100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0 for i in range(45)]

    class StubAdapter:
        provider_name = "stub_binance"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 60):
            return _make_bars(symbol, timeframe, up_closes, end=now, volume=2000.0)

    settings = Settings()
    settings.monitoring.state_dir = str(tmp_path)
    settings.monitoring.paper_execution_enabled = True
    settings.monitoring.max_candle_age_seconds = 7200

    runner = PaperTradingMonitorRunner(market_adapter=StubAdapter(), settings=settings)
    summary1 = runner.run_once([("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1)], now=now)
    assert summary1.diagnostics[0].timeframes_analyzed == ["1h", "4h"]
    assert summary1.diagnostics[0].data_quality in ("fresh_verified", "fresh_partial")
    assert summary1.paper_orders_executed == 1

    # New candle timestamp 1h later, same direction/timeframe -> blocked as duplicate
    later = now + timedelta(hours=1)
    up_closes_2 = [100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0 for i in range(46)]

    class StubAdapter2:
        provider_name = "stub_binance"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 60):
            return _make_bars(symbol, timeframe, up_closes_2, end=later, volume=2000.0)

    runner._adapter = StubAdapter2()
    summary2 = runner.run_once([("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1)], now=later)
    assert summary2.diagnostics[0].execution_status == "DUPLICATE_SIGNAL_BLOCKED"
    assert summary2.paper_orders_executed == 0
    _ = StrategyDefinition  # keep import verified
