"""Phase 16.4 tests for central ExecutionGate pre-execution validation and paper routing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.exceptions import LiveExecutionUnauthorizedError, OrderValidationError
from trademind.core.models import AssetClass, OrderRequest, OrderSide, OrderType, Timeframe
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.execution.gate import ExecutionGate
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.intelligence.signals.risk import RiskManagementEngine, RiskPolicy
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def _sig(
    signal_id: str,
    *,
    symbol: str = "BTCUSDT",
    market: AssetClass = AssetClass.CRYPTO,
    direction: TradeDecision = TradeDecision.LONG,
    entry: float = 95000.0,
    stop: float = 94000.0,
    tp1: float = 97000.0,
    size: float = 0.5,
    now: datetime,
    expiry_hours: float = 4.0,
) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=signal_id,
        asset=symbol,
        exchange_or_provider="binance",
        market_type=market,
        direction=direction,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=entry,
        stop_loss=stop,
        take_profit_1=tp1,
        risk_reward=2.0,
        position_size=size,
        risk_amount=500.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=expiry_hours),
        confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )


@pytest.mark.unit
def test_execution_gate_valid_paper_execution_and_duplicate_block(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    paper = PaperTradingEngine(initial_balance=100_000.0)
    gate = ExecutionGate(store)

    store.create_proposal(
        _sig("SIG-OK", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    # Unapproved signal blocked
    unapproved = gate.execute_paper(
        "SIG-OK",
        paper_engine=paper,
        current_price=95000.0,
        market_data_timestamp=now,
        now=now,
    )
    assert unapproved.allowed is False
    assert paper.portfolio_report().order_history == []

    # Approve and execute in paper mode
    store.approve("SIG-OK", now=now)
    res = gate.execute_paper(
        "SIG-OK",
        paper_engine=paper,
        current_price=95000.0,
        market_data_timestamp=now,
        now=now,
    )
    assert res.allowed is True
    assert res.proposal is not None
    assert res.proposal.state == ReviewLifecycleState.EXECUTED
    rep = paper.portfolio_report()
    assert len(rep.order_history) == 1
    assert len(rep.open_positions) == 1
    assert rep.cash_balance < 100_000.0

    # Duplicate execution blocked
    dup = gate.execute_paper(
        "SIG-OK",
        paper_engine=paper,
        current_price=95000.0,
        market_data_timestamp=now,
        now=now,
    )
    assert dup.allowed is False
    assert len(paper.portfolio_report().order_history) == 1


@pytest.mark.unit
def test_execution_gate_rejects_all_failure_modes(tmp_path: Path) -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)  # Saturday UTC
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    paper = PaperTradingEngine(initial_balance=100_000.0)
    gate = ExecutionGate(store)

    # 1. Material price drift invalidates approval & requires fresh approval
    store.create_proposal(
        _sig("SIG-DRIFT", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-DRIFT", now=now)
    drift_res = gate.execute_paper(
        "SIG-DRIFT",
        paper_engine=paper,
        current_price=105000.0,  # >5% drift
        market_data_timestamp=now,
        now=now,
    )
    assert drift_res.allowed is False
    assert drift_res.requires_fresh_approval is True
    assert store.get("SIG-DRIFT").state == ReviewLifecycleState.INVALIDATED  # type: ignore[union-attr]

    # 2. Stale data invalidates approval
    store.create_proposal(
        _sig("SIG-STALE", now=now + timedelta(minutes=1)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-STALE", now=now)
    stale_res = gate.execute_paper(
        "SIG-STALE",
        paper_engine=paper,
        current_price=95000.0,
        market_data_timestamp=now - timedelta(hours=2),
        data_is_fresh=False,
        now=now,
    )
    assert stale_res.allowed is False
    assert stale_res.requires_fresh_approval is True

    # 3. Closed equity market rejected when require_market_open=True
    store.create_proposal(
        _sig(
            "SIG-CLOSED",
            symbol="AAPL",
            market=AssetClass.EQUITY,
            entry=200.0,
            stop=195.0,
            tp1=210.0,
            size=5.0,
            now=now,
        ),
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-CLOSED", now=now)
    closed_res = gate.execute_paper(
        "SIG-CLOSED",
        paper_engine=paper,
        current_price=200.0,
        market_data_timestamp=now,
        require_market_open=True,
        now=now,
    )
    assert closed_res.allowed is False
    assert "closed" in (closed_res.failure_reason or "").lower()

    # 4. Unsupported contract rejected
    store.create_proposal(
        _sig(
            "SIG-SPX",
            symbol="SPX",
            market=AssetClass.INDEX,
            entry=5800.0,
            stop=5750.0,
            tp1=5900.0,
            size=1.0,
            now=now,
        ),
        reference_price=5800.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-SPX", now=now)
    spx_res = gate.execute_paper(
        "SIG-SPX",
        paper_engine=paper,
        current_price=5800.0,
        market_data_timestamp=now,
        now=now,
    )
    assert spx_res.allowed is False

    # 5. Insufficient balance rejected
    low_paper = PaperTradingEngine(initial_balance=100.0)
    store.create_proposal(
        _sig("SIG-BAL", size=0.5, now=now + timedelta(minutes=2)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-BAL", now=now)
    bal_res = gate.execute_paper(
        "SIG-BAL",
        paper_engine=low_paper,
        current_price=95000.0,
        market_data_timestamp=now,
        now=now,
    )
    assert bal_res.allowed is False

    # 6. Risk violation (proposed size exceeds strict policy size)
    strict_gate = ExecutionGate(
        store, risk_engine=RiskManagementEngine(policy=RiskPolicy(max_risk_per_trade_pct=0.1))
    )
    store.create_proposal(
        _sig("SIG-RISK", size=0.5, now=now + timedelta(minutes=3)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-RISK", now=now)
    risk_res = strict_gate.execute_paper(
        "SIG-RISK",
        paper_engine=paper,
        current_price=95000.0,
        market_data_timestamp=now,
        now=now,
    )
    assert risk_res.allowed is False
    assert risk_res.requires_fresh_approval is True

    # 7. Conflicting open position rejected
    conflict_paper = PaperTradingEngine(initial_balance=100_000.0)
    conflict_paper.submit_order(
        OrderRequest(
            client_order_id="seed-short",
            symbol="BTCUSDT",
            side=OrderSide.SELL,
            order_type=OrderType.MARKET,
            quantity=0.1,
        ),
        reference_price=95000.0,
    )
    store.create_proposal(
        _sig("SIG-CONF", direction=TradeDecision.LONG, now=now + timedelta(minutes=4)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-CONF", now=now)
    conf_res = gate.execute_paper(
        "SIG-CONF",
        paper_engine=conflict_paper,
        current_price=95000.0,
        market_data_timestamp=now,
        now=now,
    )
    assert conf_res.allowed is False
    assert "Conflicting" in (conf_res.failure_reason or "")

    # 8. Live execution mode blocked
    with pytest.raises(LiveExecutionUnauthorizedError):
        gate.validate(
            "SIG-CONF",
            paper_engine=paper,
            current_price=95000.0,
            market_data_timestamp=now,
            execution_mode="live",
            now=now,
        )

    # 9. Rejected signal cannot pass gate
    store.create_proposal(
        _sig("SIG-REJ", now=now + timedelta(minutes=5)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.reject("SIG-REJ", now=now)
    with pytest.raises(OrderValidationError):
        gate.validate(
            "SIG-REJ",
            paper_engine=paper,
            current_price=95000.0,
            market_data_timestamp=now,
            now=now,
        )
