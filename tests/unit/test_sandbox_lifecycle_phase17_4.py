"""Phase 17.4 mocked unit tests for order lifecycle, fills, and reconciliation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from trademind.core.exceptions import BrokerAdapterError, OrderValidationError
from trademind.core.models import (
    AssetClass,
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    Timeframe,
)
from trademind.execution.approval import ApprovalWorkflowStore
from trademind.execution.sandbox import SandboxExecutionCoordinator
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


class _MockSandboxBroker:
    is_sandbox = True

    def __init__(self, now: datetime) -> None:
        self._now = now
        self.status_queue: list[OrderResult] = []
        self.fills: list[dict[str, Any]] = []
        self.positions: list[Position] = []
        self.cancelled_ids: list[str] = []

    def connect(self) -> dict[str, Any]:
        return {"broker": "mock_sandbox", "environment": "sandbox", "equity": 100_000.0}

    def get_balance(self) -> dict[str, float]:
        return {"equity": 100_000.0, "buying_power": 100_000.0, "cash": 100_000.0}

    def get_positions(self) -> list[Position]:
        return list(self.positions)

    def submit_order(self, order: OrderRequest) -> OrderResult:
        return OrderResult(
            order_id="ord-1",
            client_order_id=order.client_order_id,
            symbol=order.symbol,
            status=OrderStatus.SUBMITTED,
            filled_quantity=0.0,
            timestamp=self._now,
        )

    def get_order_status(self, order_id: str, *, symbol: str | None = None) -> OrderResult:
        if self.status_queue:
            return self.status_queue.pop(0)
        return OrderResult(
            order_id=order_id,
            client_order_id="",
            symbol=symbol or "AAPL",
            status=OrderStatus.SUBMITTED,
            filled_quantity=0.0,
            timestamp=self._now,
        )

    def cancel_order(self, order_id: str, *, symbol: str | None = None) -> OrderResult:
        self.cancelled_ids.append(order_id)
        return OrderResult(
            order_id=order_id,
            client_order_id="",
            symbol=symbol or "AAPL",
            status=OrderStatus.CANCEL_REQUESTED,
            filled_quantity=0.0,
            timestamp=self._now,
        )

    def get_fills(self, *, symbol: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return list(self.fills)


def _sig(sid: str, *, now: datetime) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=sid,
        asset="AAPL",
        exchange_or_provider="mock_sandbox",
        market_type=AssetClass.EQUITY,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=200.0,
        stop_loss=195.0,
        take_profit_1=210.0,
        risk_reward=2.0,
        position_size=10.0,
        risk_amount=50.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )


@pytest.mark.unit
def test_partial_fill_full_fill_stale_guard_and_persistence(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    sbx_path = tmp_path / "sandbox.json"
    coord = SandboxExecutionCoordinator(sbx_path)
    broker = _MockSandboxBroker(now)

    store.create_proposal(
        _sig("SIG-PF", now=now),
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-PF", mode="sandbox", now=now)

    # Initial verification returns partial fill (4 of 10, even if provider mislabels status FILLED)
    broker.status_queue = [
        OrderResult(
            order_id="ord-1",
            client_order_id="SIG-PF",
            symbol="AAPL",
            status=OrderStatus.FILLED,
            filled_quantity=4.0,
            average_fill_price=200.2,
            timestamp=now,
        )
    ]
    rec = coord.execute_approved_signal(
        "SIG-PF",
        approval_store=store,
        broker=broker,
        current_price=200.0,
        market_data_timestamp=now,
        order_type=OrderType.LIMIT,
        now=now,
    )
    assert rec.status == OrderStatus.PARTIALLY_FILLED
    assert rec.remaining_quantity == 6.0
    assert rec.actual_slippage is not None

    # Sync full fill + individual fill records + fees
    t2 = now + timedelta(minutes=2)
    broker.fills = [
        {"id": "fill-1", "qty": 4.0, "price": 200.2, "commission": 0.5},
        {"id": "fill-2", "qty": 6.0, "price": 200.1, "commission": 0.75},
    ]
    broker.status_queue = [
        OrderResult(
            order_id="ord-1",
            client_order_id="SIG-PF",
            symbol="AAPL",
            status=OrderStatus.FILLED,
            filled_quantity=10.0,
            average_fill_price=200.14,
            timestamp=t2,
        )
    ]
    synced = coord.sync_order_status("SIG-PF", broker=broker, now=t2)
    assert synced.status == OrderStatus.FILLED
    assert synced.remaining_quantity == 0.0
    assert len(synced.fills) == 2
    assert synced.actual_fees == 1.25
    assert len(synced.status_history) == 2

    # Stale older status response must NOT overwrite FILLED
    broker.status_queue = [
        OrderResult(
            order_id="ord-1",
            client_order_id="SIG-PF",
            symbol="AAPL",
            status=OrderStatus.SUBMITTED,
            filled_quantity=0.0,
            timestamp=now - timedelta(minutes=5),
        )
    ]
    unchanged = coord.sync_order_status("SIG-PF", broker=broker, now=t2 + timedelta(minutes=1))
    assert unchanged.status == OrderStatus.FILLED
    assert unchanged.filled_quantity == 10.0

    # Reload from disk preserves history & fills
    reloaded = SandboxExecutionCoordinator(sbx_path)
    loaded_rec = reloaded.get_order("SIG-PF")
    assert loaded_rec is not None
    assert len(loaded_rec.fills) == 2
    assert loaded_rec.actual_fees == 1.25


@pytest.mark.unit
def test_verified_cancellation_rejection_and_position_reconciliation(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    coord = SandboxExecutionCoordinator(tmp_path / "sandbox.json")
    broker = _MockSandboxBroker(now)

    # 1. Verified cancellation (pre-check SUBMITTED -> cancel -> post-check CANCELLED)
    store.create_proposal(
        _sig("SIG-CAN", now=now),
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-CAN", mode="sandbox", now=now)
    broker.status_queue = [
        OrderResult(
            order_id="ord-1",
            client_order_id="SIG-CAN",
            symbol="AAPL",
            status=OrderStatus.SUBMITTED,
            filled_quantity=0.0,
            timestamp=now,
        ),
        OrderResult(
            order_id="ord-1",
            client_order_id="SIG-CAN",
            symbol="AAPL",
            status=OrderStatus.SUBMITTED,
            filled_quantity=0.0,
            timestamp=now + timedelta(seconds=1),
        ),
        OrderResult(
            order_id="ord-1",
            client_order_id="SIG-CAN",
            symbol="AAPL",
            status=OrderStatus.CANCELLED,
            filled_quantity=0.0,
            timestamp=now + timedelta(seconds=2),
        ),
    ]
    coord.execute_approved_signal(
        "SIG-CAN",
        approval_store=store,
        broker=broker,
        current_price=200.0,
        market_data_timestamp=now,
        order_type=OrderType.LIMIT,
        now=now,
    )
    cancelled = coord.cancel_sandbox_order("SIG-CAN", broker=broker, now=now + timedelta(seconds=2))
    assert cancelled.status == OrderStatus.CANCELLED
    assert any(h["status"] == OrderStatus.CANCEL_REQUESTED.value for h in cancelled.status_history)

    # Terminal order cannot be cancelled again
    with pytest.raises(OrderValidationError, match="terminal"):
        coord.cancel_sandbox_order("SIG-CAN", broker=broker, now=now + timedelta(seconds=3))

    # 2. Rejected order raises BrokerAdapterError
    store.create_proposal(
        _sig("SIG-REJ", now=now + timedelta(minutes=1)),
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-REJ", mode="sandbox", now=now)
    broker.status_queue = [
        OrderResult(
            order_id="ord-rej",
            client_order_id="SIG-REJ",
            symbol="AAPL",
            status=OrderStatus.REJECTED,
            filled_quantity=0.0,
            timestamp=now,
        )
    ]
    with pytest.raises(BrokerAdapterError, match="rejected"):
        coord.execute_approved_signal(
            "SIG-REJ",
            approval_store=store,
            broker=broker,
            current_price=200.0,
            market_data_timestamp=now,
            now=now,
        )

    # 3. Position reconciliation detects external, missing, and quantity mismatch
    broker.positions = [
        Position(
            symbol="AAPL",
            asset_class=AssetClass.EQUITY,
            side=OrderSide.BUY,
            quantity=5.0,
            entry_price=200.0,
            opened_at=now,
        ),
        Position(
            symbol="MSFT",
            asset_class=AssetClass.EQUITY,
            side=OrderSide.BUY,
            quantity=3.0,
            entry_price=400.0,
            opened_at=now,
        ),
    ]
    rep = coord.reconcile_positions(
        broker=broker,
        internal_positions={"AAPL": ("long", 10.0), "NVDA": ("long", 2.0)},
        now=now,
    )
    assert rep.in_sync is False
    assert rep.new_external_positions == ["MSFT"]
    assert rep.missing_on_broker == ["NVDA"]
    assert rep.quantity_mismatches[0]["symbol"] == "AAPL"
    assert len(rep.warnings) == 3
