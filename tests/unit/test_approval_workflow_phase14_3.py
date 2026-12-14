"""Deterministic isolated tests for Phase 14.3 Manual Signal Review & Approval Workflow."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.cli import main as cli_main
from trademind.core.config import Settings
from trademind.core.exceptions import (
    BrokerAdapterError,
    LiveExecutionUnauthorizedError,
    OrderValidationError,
)
from trademind.core.models import AssetClass, Timeframe
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.skill_router import (
    ConversationalIntent,
    parse_conversational_intent,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def _sig(
    sid: str,
    *,
    now: datetime,
    direction: TradeDecision = TradeDecision.LONG,
    entry: float | None = 100.0,
    sl: float | None = 95.0,
    tp: float | None = 110.0,
    size: float = 10.0,
) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=sid,
        asset="BTCUSDT",
        exchange_or_provider="binance",
        market_type=AssetClass.CRYPTO,
        direction=direction,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=entry,
        stop_loss=sl,
        take_profit_1=tp,
        risk_reward=2.0 if direction != TradeDecision.NO_TRADE else None,
        position_size=size if direction != TradeDecision.NO_TRADE else 0.0,
        risk_amount=50.0 if direction != TradeDecision.NO_TRADE else 0.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(score=0.8, tier=ConfidenceTier.HIGH),
        strategy_name="trend_following",
    )


@pytest.mark.unit
def test_conversational_approval_and_casual_rejection() -> None:
    p_app = parse_conversational_intent("Approve signal SIG-123 for paper execution.")
    assert p_app.intent == ConversationalIntent.APPROVE_SIGNAL
    assert p_app.explicit_approval is True
    assert p_app.target_signal_id == "SIG-123"
    assert p_app.requested_execution_mode == "paper"

    p_rej = parse_conversational_intent("Reject signal SIG-123.")
    assert p_rej.intent == ConversationalIntent.REJECT_SIGNAL
    assert p_rej.target_signal_id == "SIG-123"

    p_can = parse_conversational_intent("Cancel signal SIG-123.")
    assert p_can.intent == ConversationalIntent.CANCEL_SIGNAL

    assert (
        parse_conversational_intent("Review pending signals.").intent
        == ConversationalIntent.REVIEW_PENDING_SIGNALS
    )
    assert (
        parse_conversational_intent("View approval history.").intent
        == ConversationalIntent.VIEW_APPROVAL_HISTORY
    )

    # Casual remarks must NEVER be treated as trading authorization
    for casual in ("looks good", "interesting", "analyze this"):
        res = parse_conversational_intent(casual)
        assert res.explicit_approval is False
        assert res.intent != ConversationalIntent.APPROVE_SIGNAL


@pytest.mark.unit
def test_approval_execution_restart_and_duplicates(tmp_path: Path) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    store_path = tmp_path / "signal_approvals.json"
    store = ApprovalWorkflowStore(store_path)

    # NO_TRADE rejected from creating proposal
    with pytest.raises(OrderValidationError, match="NO_TRADE"):
        store.create_proposal(
            _sig("s-no", now=now, direction=TradeDecision.NO_TRADE, entry=None, sl=None, tp=None),
            reference_price=100.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )

    prop = store.create_proposal(
        _sig("SIG-100", now=now),
        reference_price=100.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    assert prop.state == ReviewLifecycleState.PENDING_REVIEW
    assert len(store.list_pending(now=now)) == 1

    # Restart recovery before approval
    store_reloaded = ApprovalWorkflowStore(store_path)
    assert store_reloaded.get("SIG-100") is not None

    approved = store_reloaded.approve("SIG-100", now=now + timedelta(minutes=5))
    assert approved.state == ReviewLifecycleState.APPROVED

    # Duplicate approval rejected
    with pytest.raises(OrderValidationError, match="Invalid signal review transition"):
        store_reloaded.approve("SIG-100", now=now + timedelta(minutes=6))

    paper = PaperTradingEngine(initial_balance=100_000.0)
    executed = store_reloaded.execute_approved(
        "SIG-100",
        paper_engine=paper,
        current_price=100.0,
        market_data_timestamp=now + timedelta(minutes=10),
        now=now + timedelta(minutes=10),
    )
    assert executed.state == ReviewLifecycleState.EXECUTED
    assert paper.portfolio_report().open_positions_count == 1
    assert paper.portfolio_report().total_fees_paid > 0

    # Duplicate execution rejected
    with pytest.raises(OrderValidationError, match="not APPROVED"):
        store_reloaded.execute_approved(
            "SIG-100",
            paper_engine=paper,
            current_price=100.0,
            market_data_timestamp=now,
            now=now + timedelta(minutes=11),
        )


@pytest.mark.unit
def test_rejection_expiry_cancel_modified_params_risk_and_live_boundary(tmp_path: Path) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    paper = PaperTradingEngine(initial_balance=100_000.0)

    # Rejection
    store.create_proposal(
        _sig("SIG-REJ", now=now),
        reference_price=100.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.reject("SIG-REJ", now=now)
    with pytest.raises(OrderValidationError, match="not APPROVED"):
        store.execute_approved(
            "SIG-REJ", paper_engine=paper, current_price=100.0, market_data_timestamp=now, now=now
        )

    # Cancellation
    store.create_proposal(
        _sig("SIG-CAN", now=now),
        reference_price=100.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.cancel("SIG-CAN", now=now)
    with pytest.raises(OrderValidationError, match="not APPROVED"):
        store.execute_approved(
            "SIG-CAN", paper_engine=paper, current_price=100.0, market_data_timestamp=now, now=now
        )

    # Expiration
    store.create_proposal(
        _sig("SIG-EXP", now=now),
        reference_price=100.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    with pytest.raises(OrderValidationError, match="expired"):
        store.approve("SIG-EXP", now=now + timedelta(hours=6))

    # Modified order parameters detected
    store.create_proposal(
        _sig("SIG-MOD", now=now),
        reference_price=100.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-MOD", now=now)
    # Tamper with stored position_size
    tampered = store._proposals["SIG-MOD"].model_copy(
        update={
            "proposed_order": store._proposals["SIG-MOD"].proposed_order.model_copy(
                update={"position_size": 9999.0}
            )
        }
    )
    store._proposals["SIG-MOD"] = tampered
    with pytest.raises(OrderValidationError, match="modified"):
        store.execute_approved(
            "SIG-MOD", paper_engine=paper, current_price=100.0, market_data_timestamp=now, now=now
        )
    assert store.get("SIG-MOD").state == ReviewLifecycleState.INVALIDATED  # type: ignore[union-attr]

    # Price moved past stop-loss invalidates approval
    store.create_proposal(
        _sig("SIG-INV", now=now),
        reference_price=100.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-INV", now=now)
    with pytest.raises(OrderValidationError, match="materially"):
        store.execute_approved(
            "SIG-INV", paper_engine=paper, current_price=90.0, market_data_timestamp=now, now=now
        )
    assert store.get("SIG-INV").state == ReviewLifecycleState.INVALIDATED  # type: ignore[union-attr]

    # Risk failure: proposed size (5.0) exceeds permitted size on $100 account -> INVALIDATED
    small_paper = PaperTradingEngine(initial_balance=100.0)
    store.create_proposal(
        _sig("SIG-FAIL", now=now, size=5.0),
        reference_price=100.0,
        account_equity=100.0,
        available_balance=100.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-FAIL", now=now)
    with pytest.raises(OrderValidationError, match="exceeds permitted risk size"):
        store.execute_approved(
            "SIG-FAIL",
            paper_engine=small_paper,
            current_price=100.0,
            market_data_timestamp=now,
            now=now,
        )
    assert store.get("SIG-FAIL").state == ReviewLifecycleState.INVALIDATED  # type: ignore[union-attr]

    # Live mode blocked by default & missing broker connection
    store.create_proposal(
        _sig("SIG-LIVE-1", now=now),
        reference_price=100.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-LIVE-1", mode="live", now=now)
    with pytest.raises(LiveExecutionUnauthorizedError):
        store.execute_approved(
            "SIG-LIVE-1",
            paper_engine=paper,
            current_price=100.0,
            market_data_timestamp=now,
            settings=Settings(_env_file=None),
            now=now,
        )

    live_cfg = Settings(_env_file=None)
    live_cfg.execution.mode = "live"
    live_cfg.execution.live_trading_enabled = True
    store.create_proposal(
        _sig("SIG-LIVE-2", now=now),
        reference_price=100.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-LIVE-2", mode="live", now=now)
    with pytest.raises(BrokerAdapterError, match="No live broker"):
        store.execute_approved(
            "SIG-LIVE-2",
            paper_engine=paper,
            current_price=100.0,
            market_data_timestamp=now,
            settings=live_cfg,
            live_executor=None,
            live_confirmation=True,
            now=now,
        )

    # CLI skill review & history commands
    assert (
        cli_main(
            [
                "skill",
                "--query",
                "Review pending signals.",
                "--state-dir",
                str(tmp_path),
                "--offline",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "skill",
                "--query",
                "View approval history.",
                "--state-dir",
                str(tmp_path),
                "--offline",
            ]
        )
        == 0
    )
