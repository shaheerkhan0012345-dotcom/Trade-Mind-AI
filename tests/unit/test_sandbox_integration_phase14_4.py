"""Deterministic mocked tests for Phase 14.4 Broker & Exchange Sandbox Integration.

NOTE: All HTTP and CCXT client responses in this file are mocked test fixtures,
never live sandbox or real-money executions.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from trademind.cli import main as cli_main
from trademind.core.exceptions import BrokerAdapterError, OrderValidationError
from trademind.core.models import AssetClass, OrderStatus, OrderType, Timeframe
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.execution.brokers.alpaca import AlpacaBrokerAdapter
from trademind.execution.brokers.ccxt_adapter import CCXTBrokerAdapter
from trademind.execution.sandbox import SandboxExecutionCoordinator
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


def _sig(sid: str, now: datetime, size: float = 10.0) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=sid,
        asset="AAPL",
        exchange_or_provider="alpaca",
        market_type=AssetClass.EQUITY,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.SWING,
        timeframe=Timeframe.D1,
        data_timestamp=now,
        entry_price=150.0,
        stop_loss=140.0,
        take_profit_1=170.0,
        risk_reward=2.0,
        position_size=size,
        risk_amount=100.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(score=0.82, tier=ConfidenceTier.HIGH),
        strategy_name="trend_following",
    )


@pytest.mark.unit
def test_alpaca_sandbox_connection_auth_timeout_ratelimit_and_market_status() -> None:
    def ok_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v2/account":
            return httpx.Response(
                200,
                json={
                    "id": "acct-1",
                    "status": "ACTIVE",
                    "currency": "USD",
                    "cash": "50000",
                    "equity": "50000",
                    "buying_power": "50000",
                },
            )
        if req.url.path == "/v2/positions":
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "AAPL",
                        "qty": "5",
                        "side": "long",
                        "avg_entry_price": "150",
                        "current_price": "152",
                        "unrealized_pl": "10",
                    }
                ],
            )
        if req.url.path == "/v2/clock":
            return httpx.Response(200, json={"is_open": True, "timestamp": "2026-12-14T15:00:00Z"})
        return httpx.Response(404)

    alp = AlpacaBrokerAdapter(
        api_key="k", api_secret="s", paper=True, transport=httpx.MockTransport(ok_handler)
    )
    acct = alp.connect()
    assert acct["environment"] == "sandbox_paper"
    assert alp.get_balance()["buying_power"] == 50000.0
    assert len(alp.get_positions()) == 1
    assert alp.get_market_status()["is_open"] is True
    alp.close()

    # Auth failure (401)
    alp_auth = AlpacaBrokerAdapter(
        api_key="bad",
        api_secret="bad",
        paper=True,
        transport=httpx.MockTransport(lambda req: httpx.Response(401)),
    )
    with pytest.raises(BrokerAdapterError, match="authentication failed"):
        alp_auth.connect()
    alp_auth.close()

    # Rate limit (429)
    alp_rl = AlpacaBrokerAdapter(
        api_key="k",
        api_secret="s",
        paper=True,
        transport=httpx.MockTransport(lambda req: httpx.Response(429)),
    )
    with pytest.raises(BrokerAdapterError, match="rate limit"):
        alp_rl.get_balance()
    alp_rl.close()

    # Timeout
    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    alp_to = AlpacaBrokerAdapter(
        api_key="k",
        api_secret="s",
        paper=True,
        transport=httpx.MockTransport(timeout_handler),
    )
    with pytest.raises(BrokerAdapterError, match="timed out"):
        alp_to.get_account()
    alp_to.close()


@pytest.mark.unit
def test_sandbox_workflow_fills_partial_rejection_cancel_duplicates_and_recovery(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    order_status_state = {"status": "filled", "filled_qty": "10", "avg_price": "150.25"}

    def broker_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v2/account":
            return httpx.Response(
                200,
                json={
                    "id": "sbx-1",
                    "status": "ACTIVE",
                    "cash": "100000",
                    "equity": "100000",
                    "buying_power": "100000",
                },
            )
        if req.url.path == "/v2/positions":
            return httpx.Response(200, json=[])
        if req.method == "POST" and req.url.path == "/v2/orders":
            return httpx.Response(
                200,
                json={"id": "ord-1", "symbol": "AAPL", "status": "accepted", "filled_qty": "0"},
            )
        if req.method == "GET" and req.url.path == "/v2/orders/ord-1":
            return httpx.Response(
                200,
                json={
                    "id": "ord-1",
                    "symbol": "AAPL",
                    "status": order_status_state["status"],
                    "filled_qty": order_status_state["filled_qty"],
                    "filled_avg_price": order_status_state["avg_price"],
                },
            )
        if req.method == "DELETE" and req.url.path == "/v2/orders/ord-1":
            return httpx.Response(204)
        return httpx.Response(404)

    broker = AlpacaBrokerAdapter(
        api_key="k",
        api_secret="s",
        paper=True,
        read_only=False,
        transport=httpx.MockTransport(broker_handler),
    )
    approvals = ApprovalWorkflowStore(tmp_path / "approvals.json")
    coord = SandboxExecutionCoordinator(tmp_path / "sandbox_orders.json")

    approvals.create_proposal(
        _sig("SBX-1", now),
        reference_price=150.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    # Unapproved signal blocked
    with pytest.raises(OrderValidationError, match="not APPROVED"):
        coord.execute_approved_signal(
            "SBX-1",
            approval_store=approvals,
            broker=broker,
            current_price=150.0,
            market_data_timestamp=now,
            now=now,
        )

    approvals.approve("SBX-1", mode="sandbox", now=now)
    rec = coord.execute_approved_signal(
        "SBX-1",
        approval_store=approvals,
        broker=broker,
        current_price=150.0,
        market_data_timestamp=now,
        now=now,
    )
    assert rec.status == OrderStatus.FILLED
    assert rec.average_fill_price == 150.25
    assert approvals.get("SBX-1").state == ReviewLifecycleState.EXECUTED  # type: ignore[union-attr]

    # Duplicate request blocked
    with pytest.raises(OrderValidationError):
        coord.execute_approved_signal(
            "SBX-1",
            approval_store=approvals,
            broker=broker,
            current_price=150.0,
            market_data_timestamp=now,
            now=now,
        )

    # Restart recovery
    coord_reloaded = SandboxExecutionCoordinator(tmp_path / "sandbox_orders.json")
    assert coord_reloaded.get_last_order() is not None
    assert coord_reloaded.get_last_order().order_id == "ord-1"  # type: ignore[union-attr]

    # Partial fill + refresh + cancel
    order_status_state.update(
        {"status": "partially_filled", "filled_qty": "4", "avg_price": "150.1"}
    )
    approvals.create_proposal(
        _sig("SBX-2", now),
        reference_price=150.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    approvals.approve("SBX-2", mode="sandbox", now=now)
    part_rec = coord_reloaded.execute_approved_signal(
        "SBX-2",
        approval_store=approvals,
        broker=broker,
        current_price=150.0,
        market_data_timestamp=now,
        order_type=OrderType.LIMIT,
        now=now,
    )
    assert part_rec.status == OrderStatus.PARTIALLY_FILLED
    assert part_rec.filled_quantity == 4.0

    order_status_state.update({"status": "filled", "filled_qty": "10"})
    refreshed = coord_reloaded.refresh_order_status("ord-1", broker)
    assert refreshed.status == OrderStatus.FILLED

    cancelled = coord_reloaded.cancel_pending_order("ord-1", broker)
    assert cancelled.status == OrderStatus.CANCELLED

    # Broker order rejection -> FAILED
    order_status_state.update({"status": "rejected", "filled_qty": "0", "avg_price": None})  # type: ignore[dict-item]
    approvals.create_proposal(
        _sig("SBX-3", now),
        reference_price=150.0,
        account_equity=100_000.0,
        available_balance=100_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    approvals.approve("SBX-3", mode="sandbox", now=now)
    with pytest.raises(BrokerAdapterError, match="rejected"):
        coord_reloaded.execute_approved_signal(
            "SBX-3",
            approval_store=approvals,
            broker=broker,
            current_price=150.0,
            market_data_timestamp=now,
            now=now,
        )
    assert approvals.get("SBX-3").state == ReviewLifecycleState.FAILED  # type: ignore[union-attr]

    # Non-sandbox broker refused
    live_alp = AlpacaBrokerAdapter(
        api_key="k",
        api_secret="s",
        paper=False,
        transport=httpx.MockTransport(broker_handler),
    )
    with pytest.raises(BrokerAdapterError, match="Refusing non-sandbox"):
        coord_reloaded.verify_sandbox_environment(live_alp)
    live_alp.close()
    broker.close()


@pytest.mark.unit
def test_ccxt_sandbox_and_conversational_commands(tmp_path: Path) -> None:
    class StubCCXT:
        def __init__(self) -> None:
            self.sandbox_enabled = False

        def set_sandbox_mode(self, enabled: bool) -> None:
            self.sandbox_enabled = enabled

        def fetch_balance(self) -> dict[str, Any]:
            return {"USDT": {"free": 25000.0, "total": 25000.0}}

        def create_order(
            self, symbol, type, side, amount, price=None, params=None
        ) -> dict[str, Any]:
            return {"id": "ccxt-1", "status": "closed", "filled": amount, "average": 50000.0}

        def fetch_order(self, id, symbol=None) -> dict[str, Any]:
            return {"id": id, "status": "closed", "filled": 0.1, "average": 50000.0}

        def cancel_order(self, id, symbol=None) -> dict[str, Any]:
            return {"id": id, "status": "canceled"}

    ccxt_ad = CCXTBrokerAdapter(StubCCXT(), sandbox=True, read_only=True)
    acct = ccxt_ad.connect()
    assert acct["environment"] == "sandbox"
    assert ccxt_ad.get_market_status()["is_open"] is True

    assert (
        parse_conversational_intent("Show my connected sandbox account.").intent
        == ConversationalIntent.SANDBOX_ACCOUNT
    )
    assert (
        parse_conversational_intent("Show the status of my last order.").intent
        == ConversationalIntent.SANDBOX_LAST_ORDER
    )
    assert (
        parse_conversational_intent("Cancel my pending sandbox order.").intent
        == ConversationalIntent.SANDBOX_CANCEL_ORDER
    )
    p_app = parse_conversational_intent("Approve signal SBX-1 for sandbox execution.")
    assert p_app.requested_execution_mode == "sandbox"
    assert p_app.explicit_approval is True

    assert (
        cli_main(
            [
                "skill",
                "--query",
                "Show my connected sandbox account.",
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
                "Show the status of my last order.",
                "--state-dir",
                str(tmp_path),
                "--offline",
            ]
        )
        == 0
    )
