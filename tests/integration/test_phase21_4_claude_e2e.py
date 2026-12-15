"""Phase 21.4: End-to-End Conversational Scenarios (A-H) and Permission Tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.config import ExecutionSettings
from trademind.core.models import (
    AssetClass,
    MarketRegime,
    OHLCVBar,
    Timeframe,
)
from trademind.execution.approval import ReviewLifecycleState
from trademind.execution.conversational_approval import ConversationalApprovalHandler
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.skill_interface import SkillEngineInterface
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle
from trademind.mcp.interface import TradeMindToolInterface


def _uptrend_bars(
    n: int = 80,
    *,
    symbol: str = "BTCUSDT",
    timeframe: Timeframe = Timeframe.H1,
    end_time: datetime | None = None,
) -> list[OHLCVBar]:
    t_end = end_time or datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    step = timedelta(hours=4) if timeframe == Timeframe.H4 else timedelta(hours=1)
    t0 = t_end - step * n
    bars: list[OHLCVBar] = []
    px = 100.0
    for i in range(n):
        o = px
        px += -0.65 if i % 8 in (5, 6, 7) else 0.90
        bars.append(
            OHLCVBar(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=t0 + step * i,
                open=round(o, 4),
                high=round(max(o, px) + 0.6, 4),
                low=round(min(o, px) - 0.6, 4),
                close=round(px, 4),
                volume=1500.0,
            )
        )
    return bars


class _StubMarketAdapter:
    provider_name = "stub_market"

    def __init__(self, bars: list[OHLCVBar]) -> None:
        self._bars = bars

    def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100) -> list[OHLCVBar]:
        return self._bars[-limit:]

    def fetch_quote(self, symbol: str) -> dict[str, float]:
        return {"last": self._bars[-1].close}


@pytest.mark.integration
def test_phase21_4_scenarios_a_through_h_and_permissions(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    btc_bars = _uptrend_bars(80, symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now)
    fx_bars = _uptrend_bars(80, symbol="EURUSD", timeframe=Timeframe.H4, end_time=now)

    skill = SkillEngineInterface(
        market_adapter=_StubMarketAdapter(btc_bars),
        state_dir=tmp_path,
    )

    # A. Analyze BTCUSDT on 1h
    res_a = skill.dispatch(
        "run_unified_analysis",
        symbol="BTCUSDT",
        market="crypto",
        timeframe="1h",
        bars=btc_bars,
        as_of=now,
    )
    assert res_a.success is True
    assert res_a.result["direction"] == "BUY"

    # B. Analyze EURUSD on 4h
    res_b = skill.dispatch(
        "run_unified_analysis",
        symbol="EURUSD",
        market="forex",
        timeframe="4h",
        bars=fx_bars,
        as_of=now,
    )
    assert res_b.success is True
    assert res_b.result["instrument"] == "EURUSD"

    # C. Explain signal & D. NO_TRADE explanation
    stale_bars = _uptrend_bars(
        80, symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now - timedelta(hours=24)
    )
    res_d = skill.dispatch(
        "run_unified_analysis",
        symbol="BTCUSDT",
        market="crypto",
        timeframe="1h",
        bars=stale_bars,
        as_of=now,
    )
    assert res_d.success is True
    assert res_d.result["direction"] == "NO_TRADE"
    assert res_d.result["explanation"]["no_trade_reasons"]

    # E. Create trade proposal & F. Explicit Approval + Permission checks
    conv = ConversationalApprovalHandler(tmp_path / "signal_approvals.json")
    store = conv.store
    sig = StructuredTradeSignal(
        signal_id="SIG-E2E1",
        asset="BTCUSDT",
        exchange_or_provider="stub_market",
        market_type=AssetClass.CRYPTO,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=btc_bars[-1].close,
        stop_loss=btc_bars[-1].close - 2.0,
        take_profit_1=btc_bars[-1].close + 4.0,
        risk_reward=2.0,
        position_size=1.0,
        risk_amount=2.0,
        market_conditions=MarketRegime.TRENDING_UP.value,
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(score=0.78, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )
    prop = store.create_proposal(
        sig,
        reference_price=btc_bars[-1].close,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    assert prop.state == ReviewLifecycleState.PENDING_REVIEW

    # Ambiguous approval rejected
    amb_res = conv.handle("approve something", now=now)
    assert "ambiguous" in amb_res.message.lower() or "specify" in amb_res.message.lower()
    assert store.get("SIG-E2E1").state == ReviewLifecycleState.PENDING_REVIEW

    # Explicit approval succeeds
    app_res = conv.handle("Approve SIG-E2E1 for paper execution", now=now)
    assert app_res.success is True
    assert store.get("SIG-E2E1").state == ReviewLifecycleState.APPROVED

    # G. Paper order execution & order status check via TradeMindToolInterface
    iface = TradeMindToolInterface(state_dir=tmp_path)
    exec_res = iface.submit_approved_paper_order(
        "SIG-E2E1",
        current_price=btc_bars[-1].close,
        market_data_timestamp=now.isoformat(),
    )
    assert exec_res["success"] is True
    assert exec_res["result"]["allowed"] is True

    ord_hist = iface.get_order_history()
    assert ord_hist["success"] is True
    assert len(ord_hist["result"]["orders"]) >= 1

    # H. Historical backtest via SkillEngineInterface
    bt_res = skill.dispatch(
        "run_strategy_research",
        symbol="BTCUSDT",
        market="crypto",
        timeframe="1h",
        strategy_id="trend_following",
        bars=_uptrend_bars(180, symbol="BTCUSDT", timeframe=Timeframe.H1, end_time=now),
    )
    assert bt_res.success is True
    assert bt_res.result["active_config_unchanged"] is True

    # Missing runtime / missing adapter error handling
    no_adapter_skill = SkillEngineInterface(state_dir=tmp_path)
    err_res = no_adapter_skill.dispatch("get_market_data", symbol="BTCUSDT", market="crypto")
    assert err_res.success is False
    assert err_res.error is not None

    # Production execution remains disabled
    assert ExecutionSettings().mode == "paper"
    assert ExecutionSettings().live_trading_enabled is False
