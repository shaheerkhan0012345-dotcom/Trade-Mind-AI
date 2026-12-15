"""Phase 16.1 tests for signal lifecycle, approval boundaries, persistence, and concurrency."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.exceptions import OrderValidationError
from trademind.core.models import AssetClass, Timeframe
from trademind.execution.approval import (
    _VALID_TRANSITIONS,
    ApprovalWorkflowStore,
    ReviewLifecycleState,
    is_valid_transition,
)
from trademind.execution.conversational_approval import ConversationalApprovalHandler
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def _make_signal(
    signal_id: str = "SIG-123",
    *,
    direction: TradeDecision = TradeDecision.LONG,
    now: datetime | None = None,
    expiry_hours: float = 4.0,
) -> StructuredTradeSignal:
    ref = now or datetime.now(tz=UTC)
    is_trade = direction != TradeDecision.NO_TRADE
    return StructuredTradeSignal(
        signal_id=signal_id,
        asset="BTCUSDT",
        exchange_or_provider="binance",
        market_type=AssetClass.CRYPTO,
        direction=direction,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=ref,
        entry_price=95000.0 if is_trade else None,
        stop_loss=94000.0 if is_trade else None,
        take_profit_1=97000.0 if is_trade else None,
        risk_reward=2.0 if is_trade else None,
        position_size=0.1 if is_trade else 0.0,
        risk_amount=100.0 if is_trade else 0.0,
        market_conditions="trending_up",
        signal_expiry=ref + timedelta(hours=expiry_hours),
        confidence_assessment=ConfidenceAssessment(
            score=0.75 if is_trade else 0.0,
            tier=ConfidenceTier.MODERATE if is_trade else ConfidenceTier.NONE,
        ),
        strategy_name="trend_following",
    )


@pytest.mark.unit
def test_permitted_and_forbidden_lifecycle_transitions(tmp_path: Path) -> None:
    # Exhaustively verify every (source, target) pair against _VALID_TRANSITIONS
    for src in ReviewLifecycleState:
        for dst in ReviewLifecycleState:
            expected = dst in _VALID_TRANSITIONS[src]
            assert is_valid_transition(src, dst) is expected

    now = datetime.now(tz=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    store.create_proposal(
        _make_signal("SIG-T1", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    # Permitted: PENDING_REVIEW -> APPROVED -> EXECUTION_REQUESTED -> EXECUTED
    assert (
        store.transition_state("SIG-T1", ReviewLifecycleState.APPROVED, now=now).state
        == ReviewLifecycleState.APPROVED
    )
    assert (
        store.transition_state("SIG-T1", ReviewLifecycleState.EXECUTION_REQUESTED, now=now).state
        == ReviewLifecycleState.EXECUTION_REQUESTED
    )
    assert (
        store.transition_state("SIG-T1", ReviewLifecycleState.EXECUTED, now=now).state
        == ReviewLifecycleState.EXECUTED
    )

    # Terminal state rejects outgoing transitions
    with pytest.raises(OrderValidationError):
        store.transition_state("SIG-T1", ReviewLifecycleState.CANCELLED, now=now)

    # Forbidden shortcuts: REJECTED -> EXECUTED, EXPIRED -> APPROVED, PENDING_REVIEW -> EXECUTED
    store.create_proposal(
        _make_signal("SIG-T2", now=now + timedelta(hours=1)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    with pytest.raises(OrderValidationError):
        store.transition_state("SIG-T2", ReviewLifecycleState.EXECUTED, now=now)
    store.reject("SIG-T2", now=now)
    with pytest.raises(OrderValidationError):
        store.transition_state("SIG-T2", ReviewLifecycleState.EXECUTED, now=now)

    store.create_proposal(
        _make_signal("SIG-T3", now=now + timedelta(hours=2), expiry_hours=0.5),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    with pytest.raises(OrderValidationError, match="expired"):
        store.approve("SIG-T3", now=now + timedelta(hours=5))


@pytest.mark.unit
def test_no_trade_duplicates_persistence_and_concurrency(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store_path = tmp_path / "approvals.json"
    store = ApprovalWorkflowStore(store_path)

    # NO_TRADE rejected
    with pytest.raises(OrderValidationError, match="NO_TRADE"):
        store.create_proposal(
            _make_signal("SIG-NT", direction=TradeDecision.NO_TRADE, now=now),
            reference_price=95000.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )

    # Create valid proposal
    prop = store.create_proposal(
        _make_signal("SIG-DUP", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    # Duplicate signal_id rejected
    with pytest.raises(OrderValidationError, match="Duplicate"):
        store.create_proposal(
            _make_signal("SIG-DUP", now=now),
            reference_price=95000.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )

    # Duplicate active (instrument, timeframe, direction, timestamp) rejected even with new ID
    with pytest.raises(OrderValidationError, match="Duplicate active"):
        store.create_proposal(
            _make_signal("SIG-DUP-2", now=now),
            reference_price=95000.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )

    # Persistence reload
    reloaded = ApprovalWorkflowStore(store_path)
    assert reloaded.get("SIG-DUP") is not None
    assert reloaded.get("SIG-DUP").order_params_hash == prop.order_params_hash  # type: ignore[union-attr]

    # Concurrent approval race: only 1 of 8 threads may succeed
    def _try_approve(_: int) -> bool:
        try:
            reloaded.approve("SIG-DUP", now=now)
            return True
        except OrderValidationError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(_try_approve, range(8)))
    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 7


@pytest.mark.unit
def test_conversational_approval_requests_and_boundaries(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    handler = ConversationalApprovalHandler(tmp_path / "approvals.json")
    handler.store.create_proposal(
        _make_signal("SIG-123", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    handler.store.create_proposal(
        _make_signal("SIG-124", now=now + timedelta(hours=1)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    handler.store.create_proposal(
        _make_signal("SIG-125", now=now + timedelta(hours=2)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    # Show pending
    pending = handler.handle("Show pending signals.", now=now)
    assert pending.success is True
    assert len(pending.proposals) == 3

    # Review specific signal
    rev = handler.handle("Review signal SIG-123.", now=now)
    assert rev.success is True and rev.proposal is not None and rev.proposal.signal_id == "SIG-123"
    assert "TRADE PROPOSAL" in rev.message
    assert "Status: PENDING REVIEW" in rev.message

    # Ambiguous phrase must never approve
    amb = handler.handle("looks good, interesting setup", now=now)
    assert amb.success is False
    assert handler.store.get("SIG-123").state == ReviewLifecycleState.PENDING_REVIEW  # type: ignore[union-attr]

    # Live approval blocked in paper mode
    live_blk = handler.handle("Approve signal SIG-123 for live execution.", now=now)
    assert live_blk.success is False

    # Explicit approval transitions to APPROVED without executing
    app = handler.handle("Approve signal SIG-123.", now=now)
    assert app.success is True
    assert app.executed is False
    assert app.proposal is not None and app.proposal.state == ReviewLifecycleState.APPROVED

    # Reject and Cancel
    rej = handler.handle("Reject signal SIG-124.", now=now)
    assert (
        rej.success is True
        and rej.proposal is not None
        and rej.proposal.state == ReviewLifecycleState.REJECTED
    )
    can = handler.handle("Cancel signal SIG-125.", now=now)
    assert (
        can.success is True
        and can.proposal is not None
        and can.proposal.state == ReviewLifecycleState.CANCELLED
    )

    # Signal history
    hist = handler.handle("Show signal history.", now=now)
    assert hist.success is True and len(hist.proposals) == 3
