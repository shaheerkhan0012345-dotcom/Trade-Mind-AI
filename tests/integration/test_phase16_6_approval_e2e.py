"""Phase 16.6 end-to-end acceptance tests for manual signal review and approval."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from trademind.core.config import Settings
from trademind.core.exceptions import OrderValidationError
from trademind.core.models import AssetClass, MarketRegime, OHLCVBar, Timeframe
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.execution.conversational_approval import ConversationalApprovalHandler
from trademind.execution.gate import ExecutionGate
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.execution.proposal_presenter import TradeProposalBuilder, render_trade_proposal
from trademind.intelligence.conversational_signals import ConversationalSignalService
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
from trademind.mcp import TradeMindToolInterface


def _bars(now: datetime, count: int = 40) -> list[OHLCVBar]:
    return [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=now - timedelta(hours=count - i),
            open=94000.0 + i * 25.0,
            high=94080.0 + i * 25.0,
            low=93960.0 + i * 25.0,
            close=94040.0 + i * 25.0,
            volume=200.0 + i,
            provider="mock_binance",
        )
        for i in range(count)
    ]


class _Adapter:
    provider_name = "mock_binance"

    def __init__(self, bars: list[OHLCVBar]) -> None:
        self._bars = bars

    def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100) -> list[OHLCVBar]:
        return self._bars[-limit:]


class _BuyPipeline:
    def run(self, request: AnalysisRequest, **kwargs: Any) -> DecisionReport:
        strat = StrategyDefinition(
            name="trend_following",
            category="trend",
            entry_conditions=["HTF & LTF aligned"],
            confirmation_rules=["ADX >= 20"],
            exit_conditions=["ATR target"],
            stop_loss_methodology="1.5x ATR",
            compatible_regimes=[MarketRegime.TRENDING_UP],
            risk_constraints=["R/R >= 1.5"],
            known_limitations=["Whipsaw in ranges"],
        )
        ev = StrategyEvaluationResult(
            strategy=strat,
            eligible=True,
            fit_score=0.85,
            direction=TradeDecision.LONG,
            matched_conditions=["ADX aligned"],
        )
        return DecisionReport(
            request=request,
            market_regime=MarketRegime.TRENDING_UP,
            scenarios=ScenarioAnalysis(
                bullish_scenario="Continuation above resistance.",
                bearish_scenario="Failure below swing low.",
                neutral_scenario="Range consolidation.",
            ),
            preferred_strategy="trend_following",
            strategy_evaluations=[ev],
            decision=TradeDecision.LONG,
            evidence=["EMA(20) > EMA(50)"],
            indicators_calculated={"atr_14": 150.0, "rsi_14": 58.0},
            risk_assessment=RiskCalculation(
                max_risk_dollars=1000.0,
                suggested_entry=95000.0,
                suggested_stop_loss=94000.0,
                estimated_risk_reward=2.0,
            ),
            reasoning=ReasoningBreakdown(observed_facts=["40 closed 1h bars."]),
        )


def _sig(sid: str, *, now: datetime, expiry_h: float = 4.0) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=sid,
        asset="BTCUSDT",
        exchange_or_provider="mock_binance",
        market_type=AssetClass.CRYPTO,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=95000.0,
        stop_loss=94000.0,
        take_profit_1=97000.0,
        risk_reward=2.0,
        position_size=0.5,
        risk_amount=500.0,
        supporting_technical_evidence=["EMA(20) > EMA(50)"],
        invalidation_conditions=["Close below 94000"],
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=expiry_h),
        confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )


@pytest.mark.integration
def test_phase16_6_complete_12_step_e2e_workflow(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    bars = _bars(now)

    # Steps 1-4: Conversational analysis -> deterministic BUY signal fixture
    sig_svc = ConversationalSignalService(
        market_adapter=_Adapter(bars),
        state_dir=tmp_path,
        pipeline=_BuyPipeline(),  # type: ignore[arg-type]
    )
    sig_resp = sig_svc.generate_signal_from_request("Analyze BTCUSDT on 1h.", now=now)
    assert sig_resp.direction == "BUY"
    assert sig_resp.signal_id is not None

    # Build StructuredTradeSignal from fixture levels and create PENDING_REVIEW proposal (Steps 5-7)
    struct_sig = _sig(sig_resp.signal_id, now=now)
    detailed = TradeProposalBuilder().build(
        struct_sig,
        reference_price=95000.0,
        account_balance=100_000.0,
        available_balance=100_000.0,
        now=now,
    )
    assert "Status: PENDING REVIEW" in render_trade_proposal(detailed)

    approvals_path = tmp_path / "signal_approvals.json"
    handler = ConversationalApprovalHandler(approvals_path)
    prop = handler.store.create_proposal(
        struct_sig,
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    assert prop.state == ReviewLifecycleState.PENDING_REVIEW

    # Steps 8-9: Explicit user approval persisted
    app_res = handler.handle(f"Approve {prop.signal_id} for paper execution.", now=now)
    assert app_res.success is True
    assert app_res.executed is False
    assert app_res.proposal is not None and app_res.proposal.state == ReviewLifecycleState.APPROVED

    # Steps 10-12: Execution gate revalidates and executes in PaperTradingEngine
    paper = PaperTradingEngine(initial_balance=100_000.0)
    gate = ExecutionGate(handler.store, settings=Settings(_env_file=None))
    exec_res = gate.execute_paper(
        prop.signal_id,
        paper_engine=paper,
        current_price=95000.0,
        market_data_timestamp=now,
        now=now,
    )
    assert exec_res.allowed is True
    assert (
        exec_res.proposal is not None and exec_res.proposal.state == ReviewLifecycleState.EXECUTED
    )
    assert len(paper.portfolio_report().order_history) == 1

    # Restart recovery does not create duplicate orders
    reloaded = ApprovalWorkflowStore(approvals_path)
    rec = reloaded.recover_on_restart(paper_engine=paper, now=now)
    assert len(paper.portfolio_report().order_history) == 1
    assert rec.completed_or_rejected_count >= 1


@pytest.mark.integration
def test_phase16_6_negative_workflows_and_9_conversational_commands(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    approvals_path = tmp_path / "signal_approvals.json"
    handler = ConversationalApprovalHandler(approvals_path)
    paper = PaperTradingEngine(initial_balance=100_000.0)
    gate = ExecutionGate(handler.store, settings=Settings(_env_file=None))

    # Seed proposals
    handler.store.create_proposal(
        _sig("SIG-123", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    handler.store.create_proposal(
        _sig("SIG-REJ", now=now + timedelta(minutes=1)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    handler.store.create_proposal(
        _sig("SIG-CAN", now=now + timedelta(minutes=2)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    handler.store.create_proposal(
        _sig("SIG-EXP", now=now + timedelta(minutes=3), expiry_h=0.1),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    # All 9 conversational commands
    assert len(handler.handle("Show my pending signals.", now=now).proposals) == 4
    rev = handler.handle("Review SIG-123.", now=now)
    assert rev.success is True and "TRADE PROPOSAL" in rev.message
    risk_exp = handler.handle("Explain the risks of SIG-123.", now=now)
    assert risk_exp.success is True and "max_estimated_loss" in risk_exp.message

    # Ambiguous phrase never approves
    assert handler.handle("looks good, interesting", now=now).success is False

    # Approve, duplicate approve rejected, execute
    assert handler.handle("Approve SIG-123 for paper execution.", now=now).success is True
    assert handler.handle("Approve SIG-123 for paper execution.", now=now).success is False
    assert (
        gate.execute_paper(
            "SIG-123",
            paper_engine=paper,
            current_price=95000.0,
            market_data_timestamp=now,
            now=now,
        ).allowed
        is True
    )
    # Duplicate execution prevented
    assert (
        gate.execute_paper(
            "SIG-123",
            paper_engine=paper,
            current_price=95000.0,
            market_data_timestamp=now,
            now=now,
        ).allowed
        is False
    )

    # Reject, Cancel, Approval History, Why rejected, Last approved
    assert handler.handle("Reject SIG-REJ.", now=now).success is True
    assert handler.handle("Cancel SIG-CAN.", now=now).success is True
    assert len(handler.handle("Show my approval history.", now=now).proposals) == 4
    why_rej = handler.handle("Why was SIG-REJ rejected?", now=now)
    assert why_rej.success is True and why_rej.proposal is not None
    last_app = handler.handle("What happened to my last approved signal?", now=now)
    assert last_app.success is True and last_app.proposals[0].signal_id == "SIG-123"

    # Rejected, Cancelled, Expired cannot execute
    for sid in ("SIG-REJ", "SIG-CAN", "SIG-EXP"):
        assert (
            gate.execute_paper(
                sid,
                paper_engine=paper,
                current_price=95000.0,
                market_data_timestamp=now,
                now=now + timedelta(hours=1),
            ).allowed
            is False
        )

    # Security defaults & no live execution tool
    cfg = Settings(_env_file=None)
    assert cfg.execution.mode == "paper"
    assert cfg.execution.live_trading_enabled is False
    assert "execute_live_order" not in TradeMindToolInterface.EXPOSED_TOOLS

    # Risk violation blocks execution
    strict_gate = ExecutionGate(
        handler.store,
        risk_engine=RiskManagementEngine(policy=RiskPolicy(max_risk_per_trade_pct=0.05)),
    )
    handler.store.create_proposal(
        _sig("SIG-RISK", now=now + timedelta(minutes=5)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    handler.store.approve("SIG-RISK", now=now)
    with pytest.raises(OrderValidationError):
        strict_gate.validate(
            "SIG-RISK",
            paper_engine=paper,
            current_price=95000.0,
            market_data_timestamp=now,
            now=now,
        )
