"""Phase 15.5 tests for conversational signal generation and explanation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from trademind.core.models import AssetClass, MarketRegime, OHLCVBar, Timeframe
from trademind.execution.tracking.tracker import SignalLifecycleStatus, SignalTracker
from trademind.intelligence.conversational_signals import (
    ConversationalSignalService,
    _validate_signal_levels,
)
from trademind.intelligence.signals.risk import RiskManagementEngine, RiskPolicy
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import (
    AnalysisRequest,
    DecisionReport,
    ReasoningBreakdown,
    RiskCalculation,
    ScenarioAnalysis,
    StrategyDefinition,
    StrategyEvaluationResult,
    TradeDecision,
    TradingStyle,
)


def _make_bars(
    symbol: str = "BTCUSDT",
    count: int = 40,
    *,
    now: datetime,
    age_hours: float = 0.0,
    flat: bool = False,
) -> list[OHLCVBar]:
    ref = now - timedelta(hours=age_hours)
    bars: list[OHLCVBar] = []
    for i in range(count):
        ts = ref - timedelta(hours=count - i)
        base = 90000.0 + (0.0 if flat else i * 35.0)
        bars.append(
            OHLCVBar(
                symbol=symbol,
                timeframe=Timeframe.H1,
                timestamp=ts,
                open=base,
                high=base + 60.0,
                low=base - 40.0,
                close=base + (1.0 if flat else 25.0),
                volume=100.0 + i,
                provider="mock_binance",
            )
        )
    return bars


class _StubMarket:
    provider_name = "mock_binance"

    def __init__(self, bars: list[OHLCVBar]) -> None:
        self._bars = bars

    def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100) -> list[OHLCVBar]:
        return self._bars[-limit:]


class _StubPipeline:
    def __init__(
        self,
        decision: TradeDecision,
        *,
        stop_loss: float | None,
        entry: float | None,
        rr: float | None,
        conflict: bool = False,
    ) -> None:
        self._decision = decision
        self._stop = stop_loss
        self._entry = entry
        self._rr = rr
        self._conflict = conflict

    def run(self, request: AnalysisRequest, **kwargs: Any) -> DecisionReport:
        strat = StrategyDefinition(
            name="trend_following",
            category="trend",
            entry_conditions=["HTF & LTF aligned"],
            confirmation_rules=["ADX >= 20"],
            exit_conditions=["ATR target"],
            stop_loss_methodology="1.5x ATR",
            compatible_regimes=[MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN],
            risk_constraints=["R/R >= 1.5"],
            known_limitations=["Whipsaw in ranges"],
        )
        ev = StrategyEvaluationResult(
            strategy=strat,
            eligible=self._decision != TradeDecision.NO_TRADE,
            fit_score=0.82 if self._decision != TradeDecision.NO_TRADE else 0.25,
            direction=self._decision,
            matched_conditions=["ADX aligned"] if self._decision != TradeDecision.NO_TRADE else [],
            failed_conditions=[]
            if self._decision != TradeDecision.NO_TRADE
            else ["Insufficient trend"],
        )
        return DecisionReport(
            request=request,
            market_regime=(
                MarketRegime.TRENDING_UP
                if self._decision == TradeDecision.LONG
                else (
                    MarketRegime.TRENDING_DOWN
                    if self._decision == TradeDecision.SHORT
                    else MarketRegime.RANGING
                )
            ),
            scenarios=ScenarioAnalysis(
                bullish_scenario="Trend continuation above resistance.",
                bearish_scenario="Breakdown below swing support.",
                neutral_scenario="Consolidation within range.",
            ),
            preferred_strategy="trend_following"
            if self._decision != TradeDecision.NO_TRADE
            else None,
            strategy_evaluations=[ev],
            decision=self._decision,
            evidence=["EMA(20) > EMA(50)", "ADX(14) = 28.5"],
            contradictory_evidence=["RSI divergence"] if self._conflict else [],
            no_trade_conditions=["Strategy conditions failed"]
            if self._decision == TradeDecision.NO_TRADE
            else [],
            indicators_calculated={"atr_14": 150.0, "rsi_14": 58.0},
            risk_assessment=RiskCalculation(
                max_risk_dollars=1000.0,
                suggested_entry=self._entry,
                suggested_stop_loss=self._stop,
                estimated_risk_reward=self._rr,
            ),
            reasoning=ReasoningBreakdown(
                observed_facts=["40 closed 1h bars analyzed."],
                calculated_values=["ADX(14)=28.5", "ATR(14)=150.0"],
            ),
        )


@pytest.mark.unit
def test_buy_sell_dedup_and_explanations(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    bars = _make_bars(now=now)

    # 1. BUY signal + deduplication + explanation queries
    buy_svc = ConversationalSignalService(
        market_adapter=_StubMarket(bars),
        state_dir=tmp_path,
        pipeline=_StubPipeline(TradeDecision.LONG, entry=91400.0, stop_loss=91000.0, rr=2.0),  # type: ignore[arg-type]
    )
    buy_res = buy_svc.generate_signal_from_request("Generate signal for BTCUSDT on 1h.", now=now)
    assert buy_res.status == "generated"
    assert buy_res.direction == "BUY"
    assert buy_res.executable_proposal_allowed is True
    assert buy_res.stop_loss == 91000.0
    assert buy_res.take_profit_levels
    assert buy_res.position_size > 0
    assert buy_res.estimated_max_loss > 0
    assert buy_res.confidence is not None

    # Repeated request on same candle returns deduplicated existing signal
    dup_res = buy_svc.generate_signal_from_request("Generate signal for BTCUSDT on 1h.", now=now)
    assert dup_res.status == "deduplicated"
    assert dup_res.deduplicated is True
    assert dup_res.signal_id == buy_res.signal_id
    assert len(SignalTracker.load(tmp_path / "signal_tracker.json").list_records()) == 1

    # Explanations
    exp_sum = buy_svc.explain_signal_request(
        "Explain this signal.", signal_id=buy_res.signal_id, now=now
    )
    assert exp_sum.found is True and exp_sum.direction == "BUY"
    exp_sl = buy_svc.explain_signal_request(
        "How was the stop loss calculated?", signal_id=buy_res.signal_id, now=now
    )
    assert exp_sl.focus == "stop_loss_methodology" and "91000" in exp_sl.answer
    exp_loss = buy_svc.explain_signal_request(
        "What is the maximum estimated loss?", signal_id=buy_res.signal_id, now=now
    )
    assert exp_loss.focus == "max_loss"
    exp_strat = buy_svc.explain_signal_request(
        "Compare the strategies.", signal_id=buy_res.signal_id, now=now
    )
    assert exp_strat.focus == "compare_strategies"

    # Expired signal cannot be treated as active
    future = now + timedelta(hours=12)
    exp_expired = buy_svc.explain_signal_request(
        "Explain this signal.", signal_id=buy_res.signal_id, now=future
    )
    assert exp_expired.expired is True
    assert "EXPIRED" in exp_expired.answer
    tracker_after = SignalTracker.load(tmp_path / "signal_tracker.json")
    assert tracker_after.list_records()[0].lifecycle_status == SignalLifecycleStatus.EXPIRED

    # 2. SELL signal in fresh dir
    sell_dir = tmp_path / "sell"
    sell_svc = ConversationalSignalService(
        market_adapter=_StubMarket(bars),
        state_dir=sell_dir,
        pipeline=_StubPipeline(TradeDecision.SHORT, entry=91400.0, stop_loss=91800.0, rr=2.0),  # type: ignore[arg-type]
    )
    sell_res = sell_svc.generate_signal_from_request("Generate signal for BTCUSDT on 1h.", now=now)
    assert sell_res.status == "generated"
    assert sell_res.direction == "SELL"
    assert sell_res.executable_proposal_allowed is True


@pytest.mark.unit
def test_no_trade_conflict_risk_rejection_invalid_levels_and_stale(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    bars = _make_bars(now=now, flat=True)

    # Real engine on flat market produces NO_TRADE naturally
    real_svc = ConversationalSignalService(
        market_adapter=_StubMarket(bars), state_dir=tmp_path / "real"
    )
    nt = real_svc.generate_signal_from_request("Generate signal for BTCUSDT on 1h.", now=now)
    assert nt.direction == "NO_TRADE"
    assert nt.executable_proposal_allowed is False
    assert nt.no_trade_explanation is not None
    assert nt.no_trade_explanation.strategies_evaluated
    rej_exp = real_svc.explain_signal_request("Why did you reject the trade?", now=now)
    assert rej_exp.focus == "why_rejected"

    # Conflicting evidence + NO_TRADE
    conflict_svc = ConversationalSignalService(
        market_adapter=_StubMarket(bars),
        state_dir=tmp_path / "conflict",
        pipeline=_StubPipeline(
            TradeDecision.NO_TRADE, entry=None, stop_loss=None, rr=None, conflict=True
        ),  # type: ignore[arg-type]
    )
    c_res = conflict_svc.generate_signal_from_request("Generate signal for BTCUSDT on 1h.", now=now)
    assert c_res.direction == "NO_TRADE"
    assert c_res.no_trade_explanation is not None
    assert c_res.no_trade_explanation.conflicting_evidence

    # Risk rejection (min_risk_reward_ratio = 5.0 rejects 2.0 R/R)
    strict_risk = RiskManagementEngine(policy=RiskPolicy(min_risk_reward_ratio=5.0))
    risk_svc = ConversationalSignalService(
        market_adapter=_StubMarket(_make_bars(now=now)),
        state_dir=tmp_path / "risk",
        risk_engine=strict_risk,
        pipeline=_StubPipeline(TradeDecision.LONG, entry=91400.0, stop_loss=91000.0, rr=2.0),  # type: ignore[arg-type]
    )
    r_res = risk_svc.generate_signal_from_request("Generate signal for BTCUSDT on 1h.", now=now)
    assert r_res.direction == "NO_TRADE"
    assert r_res.executable_proposal_allowed is False

    # Invalid levels / missing stop loss helper validation
    bad_sig = StructuredTradeSignal(
        signal_id="sig-bad",
        asset="BTCUSDT",
        exchange_or_provider="mock",
        market_type=AssetClass.CRYPTO,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=100.0,
        stop_loss=105.0,  # invalid for LONG
        take_profit_1=95.0,  # invalid for LONG
        market_conditions="test",
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(score=0.5, tier=ConfidenceTier.LOW),
    )
    errs = _validate_signal_levels(bad_sig)
    assert len(errs) == 2

    # Stale data blocked
    stale_svc = ConversationalSignalService(
        market_adapter=_StubMarket(_make_bars(now=now, age_hours=72.0)),
        state_dir=tmp_path / "stale",
    )
    stale_res = stale_svc.generate_signal_from_request(
        "Generate signal for BTCUSDT on 1h.", now=now
    )
    assert stale_res.status == "rejected"
    assert stale_res.direction == "NO_TRADE"

    # Invalid / empty market data blocked
    empty_svc = ConversationalSignalService(
        market_adapter=_StubMarket([]),
        state_dir=tmp_path / "empty",
    )
    empty_res = empty_svc.generate_signal_from_request(
        "Generate signal for BTCUSDT on 1h.", now=now
    )
    assert empty_res.status == "rejected"
    assert empty_res.direction == "NO_TRADE"
