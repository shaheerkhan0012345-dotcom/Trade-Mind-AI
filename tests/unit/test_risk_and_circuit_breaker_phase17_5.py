"""Phase 17.5 mocked unit tests for centralized risk controls, exposure, and circuit breaker."""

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
    Position,
    Timeframe,
)
from trademind.execution.approval import ApprovalWorkflowStore
from trademind.execution.reliability import CircuitBreakerState, ProviderCircuitBreaker
from trademind.execution.sandbox import SandboxExecutionCoordinator
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


class _MockReliableBroker:
    is_sandbox = True

    def __init__(self, now: datetime) -> None:
        self._now = now
        self.trading_blocked = False
        self.fail_submit = False
        self.healthy = True
        self.submitted_count = 0
        self.open_orders: list[OrderResult] = []
        self.positions: list[Position] = []

    def validate_auth(self) -> bool:
        return self.healthy

    def connect(self) -> dict[str, Any]:
        return {
            "broker": "mock_rel",
            "environment": "sandbox",
            "equity": 100_000.0,
            "trading_blocked": self.trading_blocked,
        }

    def get_account(self) -> dict[str, Any]:
        return self.connect()

    def get_balance(self) -> dict[str, float]:
        return {"equity": 100_000.0, "buying_power": 100_000.0, "cash": 100_000.0}

    def get_positions(self) -> list[Position]:
        return list(self.positions)

    def get_open_orders(self, *, symbol: str | None = None) -> list[OrderResult]:
        return list(self.open_orders)

    def submit_order(self, order: OrderRequest) -> OrderResult:
        self.submitted_count += 1
        if self.fail_submit:
            raise BrokerAdapterError("simulated submit timeout")
        return OrderResult(
            order_id=f"ord-{self.submitted_count}",
            client_order_id=order.client_order_id,
            symbol=order.symbol,
            status=OrderStatus.FILLED,
            filled_quantity=order.quantity,
            average_fill_price=200.0,
            timestamp=self._now,
        )

    def get_order_status(self, order_id: str, *, symbol: str | None = None) -> OrderResult:
        return OrderResult(
            order_id=order_id,
            client_order_id="",
            symbol=symbol or "AAPL",
            status=OrderStatus.FILLED,
            filled_quantity=10.0,
            average_fill_price=200.0,
            timestamp=self._now,
        )


def _sig(sid: str, *, now: datetime, size: float = 10.0) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=sid,
        asset="AAPL",
        exchange_or_provider="mock_rel",
        market_type=AssetClass.EQUITY,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=200.0,
        stop_loss=195.0,
        take_profit_1=210.0,
        risk_reward=2.0,
        position_size=size,
        risk_amount=50.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )


@pytest.mark.unit
def test_circuit_breaker_trips_and_recovers_only_after_health_check(tmp_path: Path) -> None:
    now = datetime(2026, 12, 14, 15, 0, tzinfo=UTC)  # Monday US regular hours
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    cb = ProviderCircuitBreaker(failure_threshold=2)
    coord = SandboxExecutionCoordinator(tmp_path / "sandbox.json", circuit_breaker=cb)
    broker = _MockReliableBroker(now)
    broker.fail_submit = True

    for idx, sid in enumerate(("SIG-CB-1", "SIG-CB-2", "SIG-CB-3")):
        store.create_proposal(
            _sig(sid, now=now + timedelta(minutes=idx)),
            reference_price=200.0,
            account_equity=100_000.0,
            available_balance=100_000.0,
            data_freshness="fresh_verified",
            now=now,
        )
        store.approve(sid, mode="sandbox", now=now)

    # First 2 failures trip breaker to OPEN
    with pytest.raises(BrokerAdapterError):
        coord.execute_approved_signal(
            "SIG-CB-1",
            approval_store=store,
            broker=broker,
            current_price=200.0,
            market_data_timestamp=now,
            now=now,
        )
    with pytest.raises(BrokerAdapterError):
        coord.execute_approved_signal(
            "SIG-CB-2",
            approval_store=store,
            broker=broker,
            current_price=200.0,
            market_data_timestamp=now,
            now=now,
        )
    assert cb.get_status("_mockreliablebroker").state == CircuitBreakerState.OPEN

    # 3rd signal is blocked BEFORE contacting broker.submit_order
    prev_submits = broker.submitted_count
    with pytest.raises(BrokerAdapterError, match="Circuit breaker OPEN"):
        coord.execute_approved_signal(
            "SIG-CB-3",
            approval_store=store,
            broker=broker,
            current_price=200.0,
            market_data_timestamp=now,
            now=now,
        )
    assert broker.submitted_count == prev_submits

    # Unhealthy check keeps breaker OPEN; healthy check reopens to CLOSED
    broker.healthy = False
    assert (
        cb.recover_with_health_check("_mockreliablebroker", broker, now=now).state
        == CircuitBreakerState.OPEN
    )
    broker.healthy = True
    assert (
        cb.recover_with_health_check("_mockreliablebroker", broker, now=now).state
        == CircuitBreakerState.CLOSED
    )

    broker.fail_submit = False
    rec = coord.execute_approved_signal(
        "SIG-CB-3",
        approval_store=store,
        broker=broker,
        current_price=200.0,
        market_data_timestamp=now,
        now=now,
    )
    assert rec.status == OrderStatus.FILLED
    audits = coord.list_execution_audits("SIG-CB-3")
    assert len(audits) == 1
    assert audits[0].final_order_status == OrderStatus.FILLED.value


@pytest.mark.unit
def test_account_restrictions_market_closed_ambiguous_submit_and_exposure(tmp_path: Path) -> None:
    saturday = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
    monday = datetime(2026, 12, 14, 15, 0, tzinfo=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    coord = SandboxExecutionCoordinator(tmp_path / "sandbox.json")
    broker = _MockReliableBroker(monday)

    # 1. Closed market rejected when require_market_open=True
    store.create_proposal(
        _sig("SIG-SAT", now=saturday),
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=saturday,
    )
    store.approve("SIG-SAT", mode="sandbox", now=saturday)
    with pytest.raises(OrderValidationError, match="closed"):
        coord.execute_approved_signal(
            "SIG-SAT",
            approval_store=store,
            broker=broker,
            current_price=200.0,
            market_data_timestamp=saturday,
            require_market_open=True,
            now=saturday,
        )

    # 2. Account trading_blocked rejected before submit_order
    broker.trading_blocked = True
    store.create_proposal(
        _sig("SIG-BLK", now=monday),
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=monday,
    )
    store.approve("SIG-BLK", mode="sandbox", now=monday)
    with pytest.raises(BrokerAdapterError, match="trading restrictions"):
        coord.execute_approved_signal(
            "SIG-BLK",
            approval_store=store,
            broker=broker,
            current_price=200.0,
            market_data_timestamp=monday,
            now=monday,
        )
    assert broker.submitted_count == 0
    broker.trading_blocked = False

    # 3. Ambiguous submit timeout reconciled via get_open_orders (no duplicate submit!)
    broker.fail_submit = True
    broker.open_orders = [
        OrderResult(
            order_id="ord-reconciled",
            client_order_id="SIG-AMB",
            symbol="AAPL",
            status=OrderStatus.SUBMITTED,
            filled_quantity=10.0,
            average_fill_price=200.0,
            timestamp=monday,
        )
    ]
    store.create_proposal(
        _sig("SIG-AMB", now=monday + timedelta(minutes=1)),
        reference_price=200.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=monday,
    )
    store.approve("SIG-AMB", mode="sandbox", now=monday)
    amb_rec = coord.execute_approved_signal(
        "SIG-AMB",
        approval_store=store,
        broker=broker,
        current_price=200.0,
        market_data_timestamp=monday,
        now=monday,
    )
    assert amb_rec.order_id == "ord-reconciled"
    assert amb_rec.status == OrderStatus.FILLED

    # 4. Portfolio exposure breakdown
    broker.positions = [
        Position(
            symbol="AAPL",
            side=OrderSide.BUY,
            quantity=10.0,
            entry_price=200.0,
            current_price=210.0,
            opened_at=monday,
        )
    ]
    exp = coord.get_portfolio_exposure(broker=broker, provider="mock_rel", now=monday)
    assert exp.total_exposure_value == 2100.0
    assert exp.by_instrument["AAPL"] == 2100.0
    assert exp.by_asset_class["equity"] == 2100.0
    assert exp.by_provider["mock_rel"] == 2100.0
    assert exp.by_direction["buy"] == 2100.0
