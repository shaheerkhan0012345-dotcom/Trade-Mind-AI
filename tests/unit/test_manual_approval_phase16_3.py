"""Phase 16.3 tests for manual approval, rejection, cancellation, audit, and tools."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.exceptions import OrderValidationError
from trademind.core.models import AssetClass, Timeframe
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.execution.conversational_approval import ConversationalApprovalHandler
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.skill_router import ConversationalIntent, parse_conversational_intent
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle
from trademind.mcp import TradeMindToolInterface


def _sig(
    signal_id: str,
    *,
    now: datetime,
    expiry_hours: float = 4.0,
) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=signal_id,
        asset="BTCUSDT",
        exchange_or_provider="binance",
        market_type=AssetClass.CRYPTO,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=95000.0,
        stop_loss=94000.0,
        take_profit_1=97000.0,
        risk_reward=2.0,
        position_size=0.1,
        risk_amount=100.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=expiry_hours),
        confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )


@pytest.mark.unit
def test_conversational_commands_and_audit_trail(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store_path = tmp_path / "signal_approvals.json"
    handler = ConversationalApprovalHandler(store_path)

    for idx, sid in enumerate(("SIG-123", "SIG-124", "SIG-125", "SIG-126")):
        handler.store.create_proposal(
            _sig(
                sid, now=now + timedelta(minutes=idx), expiry_hours=4.0 if sid != "SIG-126" else 0.1
            ),
            reference_price=95000.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )

    # Explain signal SIG-123 intent
    exp_parsed = parse_conversational_intent("Explain signal SIG-123.")
    assert exp_parsed.intent == ConversationalIntent.EXPLAIN_LATEST_SIGNAL
    assert exp_parsed.target_signal_id == "SIG-123"

    # Ambiguous & missing/wrong signal approvals fail
    assert handler.handle("looks good, go ahead", now=now).success is False
    assert handler.handle("Approve SIG-MISSING for paper execution.", now=now).success is False
    assert handler.handle("Approve signal", now=now).success is False

    # Valid approval without 'signal' keyword
    app = handler.handle("Approve SIG-123 for paper execution.", now=now)
    assert app.success is True
    assert app.executed is False
    assert app.proposal is not None and app.proposal.state == ReviewLifecycleState.APPROVED

    # Duplicate approval blocked
    dup = handler.handle("Approve SIG-123 for paper execution.", now=now)
    assert dup.success is False

    # Rejection + approval of rejected blocked
    rej = handler.handle("Reject SIG-124.", now=now)
    assert rej.success is True and rej.proposal is not None
    assert rej.proposal.state == ReviewLifecycleState.REJECTED
    assert handler.handle("Approve SIG-124 for paper execution.", now=now).success is False

    # Cancellation of pending signal
    can = handler.handle("Cancel SIG-125.", now=now)
    assert can.success is True and can.proposal is not None
    assert can.proposal.state == ReviewLifecycleState.CANCELLED

    # Cancellation blocked once EXECUTION_REQUESTED
    handler.store.transition_state("SIG-123", ReviewLifecycleState.EXECUTION_REQUESTED, now=now)
    with pytest.raises(OrderValidationError, match="already been requested"):
        handler.store.cancel("SIG-123", now=now)

    # Expired signal blocked
    assert (
        handler.handle("Approve SIG-126 for paper execution.", now=now + timedelta(hours=1)).success
        is False
    )

    # Restart recovery preserves proposals and immutable audit log
    reloaded = ApprovalWorkflowStore(store_path)
    audit = reloaded.list_audit_log("SIG-123")
    actions = [a.user_action for a in audit]
    assert "CREATE_PROPOSAL" in actions
    assert "APPROVE" in actions


@pytest.mark.unit
def test_changed_proposal_concurrent_approval_and_mcp_tools(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store_path = tmp_path / "signal_approvals.json"
    store = ApprovalWorkflowStore(store_path)
    prop = store.create_proposal(
        _sig("SIG-200", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    # Mismatched expected_params_hash rejected
    with pytest.raises(OrderValidationError, match="modified"):
        store.approve("SIG-200", expected_params_hash="deadbeef", now=now)

    # Tampered proposal parameters invalidated on approve
    tampered = prop.proposed_order.model_copy(update={"position_size": 99.0})
    store._proposals["SIG-200"] = prop.model_copy(update={"proposed_order": tampered})
    with pytest.raises(OrderValidationError, match="modified"):
        store.approve("SIG-200", now=now)
    assert store.get("SIG-200").state == ReviewLifecycleState.INVALIDATED  # type: ignore[union-attr]

    # Concurrent approval race on SIG-201
    store.create_proposal(
        _sig("SIG-201", now=now + timedelta(minutes=5)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    def _race(_: int) -> bool:
        try:
            store.approve("SIG-201", now=now)
            return True
        except OrderValidationError:
            return False

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_race, range(6)))
    assert results.count(True) == 1

    # Safe MCP tools
    store.create_proposal(
        _sig("SIG-202", now=now + timedelta(minutes=10)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    iface = TradeMindToolInterface(state_dir=tmp_path)
    assert iface.list_pending_signals()["result"]["count"] == 1
    assert iface.get_signal_details("SIG-202")["success"] is True
    assert iface.approve_signal("SIG-202", "looks good")["success"] is False
    assert iface.approve_signal("SIG-202", "Approve SIG-202 for live")["success"] is False
    ok_app = iface.approve_signal("SIG-202", "Approve SIG-202 for paper execution")
    assert ok_app["success"] is True and ok_app["result"]["executed"] is False
    hist = iface.get_approval_history("SIG-202")
    assert hist["success"] is True and len(hist["result"]["audit_log"]) >= 2
