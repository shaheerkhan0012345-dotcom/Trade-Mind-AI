"""Deterministic tests for Phase 15.1 Skill Architecture & Standardized Engine Interface."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.execution.tracking.tracker import SignalTracker
from trademind.intelligence.market_data.resolver import resolve_conversational_request
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.skill_interface import SkillEngineInterface, SkillToolResponse
from trademind.intelligence.skill_router import (
    ConversationalIntent,
    parse_conversational_intent,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def _bars(symbol: str, tf: Timeframe, now: datetime) -> list[OHLCVBar]:
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    step = timedelta(hours=1)
    start = now - step * 45
    return [
        OHLCVBar(
            symbol=symbol,
            timeframe=tf,
            timestamp=start + step * i,
            open=100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            high=102.5 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            low=99.5 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            close=101.5 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            volume=2000.0,
        )
        for i in range(45)
    ]


@pytest.mark.unit
def test_phase15_1_natural_language_requests() -> None:
    r_apple = resolve_conversational_request("Analyze Apple stock.")
    assert r_apple.symbol == "AAPL"
    assert r_apple.asset_class == AssetClass.EQUITY

    assert (
        parse_conversational_intent("Explain the latest trading signal.").intent
        == ConversationalIntent.EXPLAIN_LATEST_SIGNAL
    )
    assert (
        parse_conversational_intent("Show my paper-trading positions.").intent
        == ConversationalIntent.SHOW_PAPER_POSITIONS
    )
    assert (
        parse_conversational_intent("Analyze BTCUSDT on the 1-hour timeframe.").timeframe
        == Timeframe.H1
    )
    assert (
        parse_conversational_intent("Analyze EURUSD on the 4-hour timeframe.").timeframe
        == Timeframe.H4
    )
    assert parse_conversational_intent("Analyze the S&P 500.").instruments == ["SPX"]
    assert parse_conversational_intent("Analyze gold.").instruments == ["GC"]
    assert parse_conversational_intent("Compare BTC and ETH.").instruments == [
        "BTCUSDT",
        "ETHUSDT",
    ]


@pytest.mark.unit
def test_skill_engine_interface_standardized_responses_and_errors(tmp_path: Path) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

    class StubMarket:
        provider_name = "stub_binance"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100):
            return _bars(symbol, timeframe, now)

    class FailingMarket:
        provider_name = "down_exchange"

        def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100):
            raise RuntimeError("Provider 503 unavailable")

    # Seed an isolated signal record for explain_signal
    tracker = SignalTracker()
    tracker.record_signal(
        StructuredTradeSignal(
            signal_id="SIG-EX-1",
            asset="BTCUSDT",
            exchange_or_provider="binance",
            market_type=AssetClass.CRYPTO,
            direction=TradeDecision.NO_TRADE,
            trading_style=TradingStyle.INTRADAY,
            timeframe=Timeframe.H1,
            data_timestamp=now,
            market_conditions="ranging",
            signal_expiry=now + timedelta(hours=4),
            confidence_assessment=ConfidenceAssessment(score=0.0, tier=ConfidenceTier.NONE),
            strategy_name="none",
        ),
        rejection_reasons=["ADX < 20"],
    )
    tracker.save(tmp_path / "signal_tracker.json")

    iface = SkillEngineInterface(market_adapter=StubMarket(), state_dir=tmp_path)

    # Disallowed tool rejected (prevents arbitrary execution)
    bad_tool = iface.dispatch("os.system", cmd="whoami")
    assert isinstance(bad_tool, SkillToolResponse)
    assert bad_tool.success is False
    assert bad_tool.error is not None and bad_tool.error["type"] == "DisallowedToolError"

    # Standardized response fields
    r_id = iface.dispatch("identify_market", query="Analyze Apple stock.")
    assert r_id.success is True
    assert r_id.resolved_instrument == "AAPL"
    assert r_id.market_category == "equity"

    r_sym = iface.dispatch("resolve_symbol", symbol="EURUSD", market="forex", provider="finnhub")
    assert r_sym.success is True
    assert r_sym.resolved_instrument == "OANDA:EUR_USD"

    r_md = iface.dispatch("get_market_data", symbol="BTCUSDT", market="crypto", timeframe="1h")
    assert r_md.success is True
    assert r_md.result["count"] == 45

    r_ta = iface.dispatch("run_technical_analysis", symbol="BTCUSDT", market="crypto")
    assert r_ta.success is True
    assert r_ta.data_freshness == "validated"

    r_st = iface.dispatch("evaluate_strategies", symbol="BTCUSDT", market="crypto", now=now)
    assert r_st.success is True
    assert len(r_st.result) == 6

    r_rk = iface.dispatch(
        "calculate_risk",
        symbol="BTCUSDT",
        market="crypto",
        direction="LONG",
        entry_price=100.0,
        stop_loss=95.0,
    )
    assert r_rk.success is True
    assert r_rk.result["approved"] is True

    r_sig = iface.dispatch("generate_signal", symbol="BTCUSDT", market="crypto", now=now)
    assert r_sig.success is True
    assert "signal" in r_sig.result

    r_exp = iface.dispatch("explain_signal")
    assert r_exp.success is True
    assert r_exp.result["signal_id"] == "SIG-EX-1"

    assert iface.dispatch("get_paper_account").success is True
    assert iface.dispatch("get_positions").success is True
    assert iface.dispatch("get_performance_report").success is True

    # Provider failure is never hidden
    failing_iface = SkillEngineInterface(market_adapter=FailingMarket(), state_dir=tmp_path)
    r_fail = failing_iface.dispatch("get_market_data", symbol="BTCUSDT", market="crypto")
    assert r_fail.success is False
    assert r_fail.error is not None
    assert "503" in r_fail.error["message"]
