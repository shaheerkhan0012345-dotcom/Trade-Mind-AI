"""Phase 16.5 tests for approval persistence, append-only audit, and recovery."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.exceptions import OrderValidationError, PaperTradingError
from trademind.core.models import AssetClass, OrderRequest, OrderSide, OrderType, Timeframe
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.execution.conversational_approval import ConversationalApprovalHandler
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def _sig(signal_id: str, *, now: datetime, expiry_hours: float = 4.0) -> StructuredTradeSignal:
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
def test_restart_recovery_uncertain_execution_and_audit_jsonl(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store_path = tmp_path / "signal_approvals.json"
    store = ApprovalWorkflowStore(store_path)

    # Create proposals across pending, approved, expired, uncertain, and rejected states
    for idx, (sid, exp_h) in enumerate(
        [
            ("SIG-PEND", 4.0),
            ("SIG-APP", 4.0),
            ("SIG-EXP", 0.2),
            ("SIG-UNC-OK", 4.0),
            ("SIG-UNC-FAIL", 4.0),
            ("SIG-REJ", 4.0),
        ]
    ):
        store.create_proposal(
            _sig(sid, now=now + timedelta(minutes=idx), expiry_hours=exp_h),
            reference_price=95000.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )

    store.approve("SIG-APP", now=now)
    store.approve("SIG-UNC-OK", now=now)
    store.transition_state("SIG-UNC-OK", ReviewLifecycleState.EXECUTION_REQUESTED, now=now)
    store.approve("SIG-UNC-FAIL", now=now)
    store.transition_state("SIG-UNC-FAIL", ReviewLifecycleState.EXECUTION_REQUESTED, now=now)
    store.reject("SIG-REJ", now=now)

    # Simulate SIG-UNC-OK actually filled in PaperTradingEngine before crash
    paper = PaperTradingEngine(initial_balance=100_000.0)
    paper.submit_order(
        OrderRequest(
            client_order_id="SIG-UNC-OK",
            signal_id="SIG-UNC-OK",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=0.1,
        ),
        reference_price=95000.0,
    )

    # Simulate restart by loading fresh store
    restarted = ApprovalWorkflowStore(store_path)
    rec = restarted.recover_on_restart(paper_engine=paper, now=now + timedelta(hours=1))

    assert [p.signal_id for p in rec.pending_signals] == ["SIG-PEND"]
    assert [p.signal_id for p in rec.approved_unexecuted] == ["SIG-APP"]
    assert rec.expired_during_recovery == ["SIG-EXP"]
    assert rec.reconciled_executed == ["SIG-UNC-OK"]
    assert rec.reconciled_failed == ["SIG-UNC-FAIL"]
    assert rec.uncertain_execution_requests == []
    assert rec.completed_or_rejected_count >= 4

    # Expired proposal stays expired and cannot be approved
    with pytest.raises(OrderValidationError):
        restarted.approve("SIG-EXP", now=now + timedelta(hours=1))

    # Append-only audit JSONL exists and preserved history
    jsonl_path = store_path.with_suffix(".audit.jsonl")
    assert jsonl_path.is_file()
    lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) >= 12


@pytest.mark.unit
def test_corruption_recovery_partial_writes_and_concurrency(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store_path = tmp_path / "signal_approvals.json"
    store = ApprovalWorkflowStore(store_path)
    store.create_proposal(
        _sig("SIG-BAK-1", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    # Second save creates .bak containing SIG-BAK-1
    store.create_proposal(
        _sig("SIG-BAK-2", now=now + timedelta(minutes=1)),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    # Simulate partial/corrupted primary write
    store_path.write_text("{corrupted_json", encoding="utf-8")
    recovered = ApprovalWorkflowStore(store_path)
    assert recovered.get("SIG-BAK-1") is not None

    # Both primary and backup corrupted raises PaperTradingError
    store_path.with_suffix(".json.bak").write_text("bad", encoding="utf-8")
    with pytest.raises(PaperTradingError):
        ApprovalWorkflowStore(store_path)

    # Concurrent updates on fresh store
    conc_store = ApprovalWorkflowStore(tmp_path / "conc.json")
    conc_store.create_proposal(
        _sig("SIG-CONC", now=now),
        reference_price=95000.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )

    def _try_reject(_: int) -> bool:
        try:
            conc_store.reject("SIG-CONC", now=now)
            return True
        except OrderValidationError:
            return False

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_try_reject, range(6)))
    assert outcomes.count(True) == 1


@pytest.mark.unit
def test_conversational_history_access_queries(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    handler = ConversationalApprovalHandler(tmp_path / "signal_approvals.json")
    for idx, (sid, exp_h) in enumerate(
        [("SIG-P", 4.0), ("SIG-A", 4.0), ("SIG-R", 4.0), ("SIG-E", 0.1)]
    ):
        handler.store.create_proposal(
            _sig(sid, now=now + timedelta(minutes=idx), expiry_hours=exp_h),
            reference_price=95000.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )
    handler.store.approve("SIG-A", now=now)
    handler.store.reject("SIG-R", now=now)

    assert len(handler.handle("Show pending signals.", now=now).proposals) == 2
    assert len(handler.handle("Show recent approvals.", now=now).proposals) == 1
    assert len(handler.handle("Show rejected signals.", now=now).proposals) == 1
    assert (
        len(handler.handle("Show expired proposals.", now=now + timedelta(hours=1)).proposals) == 1
    )
    assert handler.handle("Show execution history.", now=now).success is True
    st = handler.handle("Explain the status of signal SIG-A.", now=now)
    assert st.success is True and st.proposal is not None and st.proposal.signal_id == "SIG-A"
