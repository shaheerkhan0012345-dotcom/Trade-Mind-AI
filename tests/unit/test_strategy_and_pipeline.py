"""Tests for StrategyEvaluationEngine and 18-step CentralIntelligenceEngine."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.interfaces import StrategySelector
from trademind.core.models import (
    AssetClass,
    EconomicEvent,
    EventImpact,
    OHLCVBar,
    Timeframe,
)
from trademind.intelligence.market_data import DataFreshness, MarketQuote, ProviderAttribution
from trademind.intelligence.strategy import (
    AccountConstraints,
    AnalysisRequest,
    CentralIntelligenceEngine,
    StrategyEvaluationEngine,
    TradeDecision,
    TradingStyle,
)


def _trending_up_bars(count: int = 35, *, timeframe: Timeframe = Timeframe.H1) -> list[OHLCVBar]:
    base_ts = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    step_td = timedelta(hours=4) if timeframe == Timeframe.H4 else timedelta(hours=1)
    # Clear HH/HL structure with strong final breakout on high volume
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    bars: list[OHLCVBar] = []
    for i in range(count):
        base = 100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0
        open_p = base
        close_p = base + 1.5
        if i == count - 1:
            close_p = base + 4.0
        bars.append(
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=timeframe,
                timestamp=base_ts + step_td * i,
                open=open_p,
                high=max(open_p, close_p) + 0.5,
                low=min(open_p, close_p) - 0.4,
                close=close_p,
                volume=4000.0 if i == count - 1 else 1500.0,
            )
        )
    return bars


def _choppy_bars(count: int = 30) -> list[OHLCVBar]:
    base_ts = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    bars: list[OHLCVBar] = []
    for i in range(count):
        open_p = 100.0 + (0.5 if i % 2 == 0 else -0.5)
        close_p = 100.0 + (-0.5 if i % 2 == 0 else 0.5)
        bars.append(
            OHLCVBar(
                symbol="SPY",
                timeframe=Timeframe.H1,
                timestamp=base_ts + timedelta(hours=i),
                open=open_p,
                high=101.0,
                low=99.0,
                close=close_p,
                volume=1000.0,
            )
        )
    return bars


@pytest.mark.unit
def test_pipeline_long_decision_and_reasoning_separation() -> None:
    ltf_bars = _trending_up_bars(35, timeframe=Timeframe.H1)
    htf_bars = _trending_up_bars(25, timeframe=Timeframe.H4)
    analysis_dt = max(ltf_bars[-1].timestamp, htf_bars[-1].timestamp) + timedelta(hours=4)

    quote = MarketQuote(
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        last_price=ltf_bars[-1].close,
        attribution=ProviderAttribution(
            provider="binance",
            endpoint="/api/v3/ticker/24hr",
            fetched_at=analysis_dt,
            data_timestamp=analysis_dt,
            freshness=DataFreshness.REAL_TIME,
        ),
    )

    req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        exchange="Binance",
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        higher_timeframe=Timeframe.H4,
        account=AccountConstraints(account_equity=100_000.0, max_risk_per_trade_pct=1.0),
        analysis_date=analysis_dt,
    )

    selector = StrategyEvaluationEngine()
    assert isinstance(selector, StrategySelector)

    engine = CentralIntelligenceEngine(strategy_engine=selector)
    report = engine.run(req, ltf_bars=ltf_bars, htf_bars=htf_bars, quote=quote)

    assert report.decision == TradeDecision.LONG
    assert report.preferred_strategy is not None
    assert report.risk_assessment.suggested_stop_loss is not None
    assert report.risk_assessment.suggested_take_profit is not None
    assert report.risk_assessment.estimated_risk_reward >= 1.5
    assert len(report.reasoning.observed_facts) >= 2
    assert len(report.reasoning.calculated_values) >= 2
    assert len(report.reasoning.hypotheses) >= 1
    assert "does not guarantee" in report.disclaimer


@pytest.mark.unit
def test_pipeline_forces_no_trade_on_event_blackout_delayed_data_and_chop() -> None:
    ltf_bars = _trending_up_bars(35, timeframe=Timeframe.H1)
    htf_bars = _trending_up_bars(25, timeframe=Timeframe.H4)
    analysis_dt = max(ltf_bars[-1].timestamp, htf_bars[-1].timestamp) + timedelta(hours=4)

    req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        higher_timeframe=Timeframe.H4,
        analysis_date=analysis_dt,
    )

    engine = CentralIntelligenceEngine()

    # 1. Tier-1 FOMC event within 15 minutes -> NO_TRADE
    fomc = EconomicEvent(
        id="fomc-1",
        title="FOMC Rate Decision",
        country="US",
        currency="USD",
        scheduled_at=analysis_dt + timedelta(minutes=15),
        impact=EventImpact.HIGH,
    )
    rep_event = engine.run(req, ltf_bars=ltf_bars, htf_bars=htf_bars, calendar_events=[fomc])
    assert rep_event.decision == TradeDecision.NO_TRADE
    assert any("blackout" in c for c in rep_event.no_trade_conditions)

    # 2. Delayed quote when allow_delayed_data=False -> NO_TRADE
    delayed_quote = MarketQuote(
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        last_price=115.0,
        attribution=ProviderAttribution(
            provider="alphavantage",
            endpoint="OVERVIEW",
            fetched_at=analysis_dt,
            data_timestamp=analysis_dt - timedelta(minutes=20),
            freshness=DataFreshness.DELAYED,
            is_delayed=True,
            delay_seconds=1200.0,
        ),
    )
    rep_delayed = engine.run(req, ltf_bars=ltf_bars, htf_bars=htf_bars, quote=delayed_quote)
    assert rep_delayed.decision == TradeDecision.NO_TRADE
    assert any("delayed" in c for c in rep_delayed.no_trade_conditions)

    # 3. Choppy ranging market -> NO_TRADE (never force a trade)
    chop_bars = _choppy_bars(30)
    chop_req = AnalysisRequest(
        symbol="SPY",
        market=AssetClass.EQUITY,
        timeframe=Timeframe.H1,
        analysis_date=chop_bars[-1].timestamp + timedelta(hours=1),
    )
    rep_chop = engine.run(chop_req, ltf_bars=chop_bars)
    assert rep_chop.decision == TradeDecision.NO_TRADE
