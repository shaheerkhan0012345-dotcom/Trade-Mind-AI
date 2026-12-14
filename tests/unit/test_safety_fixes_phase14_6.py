"""Regression tests for Phase 14.6 critical execution-safety fixes.

NOTE: All HTTP/broker/market fixtures are deterministic; no real orders are ever submitted.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from trademind.core.exceptions import BrokerAdapterError, OrderValidationError
from trademind.core.models import AssetClass, OrderSide, Position, Timeframe
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.execution.brokers.alpaca import AlpacaBrokerAdapter
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.execution.sandbox import SandboxExecutionCoordinator
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def _sig(
    sid: str,
    now: datetime,
    *,
    entry: float = 100.0,
    sl: float = 90.0,
    tp: float = 120.0,
    size: float = 10.0,
) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=sid,
        asset="BTCUSDT",
        exchange_or_provider="binance",
        market_type=AssetClass.CRYPTO,
        direction=TradeDecision.LONG,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=entry,
        stop_loss=sl,
        take_profit_1=tp,
        risk_reward=2.0,
        position_size=size,
        risk_amount=abs(entry - sl) * size,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(score=0.8, tier=ConfidenceTier.HIGH),
        strategy_name="trend_following",
    )


@pytest.mark.unit
def test_alpaca_sandbox_endpoint_validation_fail_closed() -> None:
    def ok(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "a1",
                "status": "ACTIVE",
                "cash": "10000",
                "equity": "10000",
                "buying_power": "10000",
            },
        )

    # 1. Default Alpaca paper endpoint
    a_def = AlpacaBrokerAdapter(
        api_key="k", api_secret="s", paper=True, transport=httpx.MockTransport(ok)
    )
    assert a_def.base_url == "https://paper-api.alpaca.markets"
    assert a_def.is_sandbox is True
    a_def.close()

    # 2. Explicit verified sandbox custom endpoint
    a_cus = AlpacaBrokerAdapter(
        api_key="k",
        api_secret="s",
        paper=True,
        base_url="https://paper-api.alpaca.markets",
        transport=httpx.MockTransport(ok),
    )
    assert a_cus.is_sandbox is True
    a_cus.close()

    # 3. Live endpoint with paper=True MUST be rejected
    with pytest.raises(BrokerAdapterError, match="rejected"):
        AlpacaBrokerAdapter(
            api_key="k",
            api_secret="s",
            paper=True,
            base_url="https://api.alpaca.markets",
        )

    # 4. Live endpoint with paper=False -> is_sandbox=False
    a_live = AlpacaBrokerAdapter(
        api_key="k", api_secret="s", paper=False, transport=httpx.MockTransport(ok)
    )
    assert a_live.is_sandbox is False
    a_live.close()

    # 5. Malformed URLs rejected
    for bad in (
        "not-a-url",
        "http://paper-api.alpaca.markets",
        "https://paper-api.alpaca.markets?x=1",
    ):
        with pytest.raises(BrokerAdapterError):
            AlpacaBrokerAdapter(api_key="k", api_secret="s", paper=True, base_url=bad)

    # 6. Unrecognized endpoint rejected
    with pytest.raises(BrokerAdapterError, match="rejected"):
        AlpacaBrokerAdapter(
            api_key="k", api_secret="s", paper=True, base_url="https://evil.example.com"
        )

    # 7. Sandbox coordinator rejects tampered adapter with live base_url
    tampered = AlpacaBrokerAdapter(
        api_key="k", api_secret="s", paper=False, transport=httpx.MockTransport(ok)
    )
    tampered.is_sandbox = True  # simulate tampered flag
    with pytest.raises(BrokerAdapterError, match="rejected"):
        SandboxExecutionCoordinator.verify_sandbox_environment(tampered)
    tampered.close()


@pytest.mark.unit
def test_position_size_enforcement_and_fail_closed_freshness(tmp_path: Path) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    paper = PaperTradingEngine(initial_balance=10_000.0)
    # With equity=10_000, max_risk=1% ($100), SL distance=$10 -> max permitted size = 10.0 units

    # Below permitted size (5.0 <= 10.0) -> executes 5.0
    s_below = _sig("S-BELOW", now, size=5.0)
    store.create_proposal(
        s_below,
        reference_price=100.0,
        account_equity=10_000.0,
        available_balance=10_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("S-BELOW", now=now)
    res_b = store.execute_approved(
        "S-BELOW", paper_engine=paper, current_price=100.0, market_data_timestamp=now, now=now
    )
    assert res_b.state == ReviewLifecycleState.EXECUTED
    assert paper.list_positions()[0].quantity == 5.0
    paper.close_position("BTCUSDT", exit_price=100.0)

    # Above permitted size (25.0 > 10.0) -> INVALIDATED, original params & hash preserved
    s_above = _sig("S-ABOVE", now, size=25.0)
    p_above = store.create_proposal(
        s_above,
        reference_price=100.0,
        account_equity=10_000.0,
        available_balance=10_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    orig_hash = p_above.order_params_hash
    store.approve("S-ABOVE", now=now)
    with pytest.raises(OrderValidationError, match="exceeds permitted risk size"):
        store.execute_approved(
            "S-ABOVE", paper_engine=paper, current_price=100.0, market_data_timestamp=now, now=now
        )
    inv = store.get("S-ABOVE")
    assert inv is not None
    assert inv.state == ReviewLifecycleState.INVALIDATED
    assert inv.proposed_order.position_size == 25.0
    assert inv.order_params_hash == orig_hash

    # Volatility-adjusted size (ATR=5.0 -> ATR%=5% > 3.5% -> 0.5x scale -> permitted=5.0)
    s_vol = _sig("S-VOL", now, size=8.0)
    store.create_proposal(
        s_vol,
        reference_price=100.0,
        account_equity=10_000.0,
        available_balance=10_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("S-VOL", now=now)
    with pytest.raises(OrderValidationError, match="exceeds permitted risk size"):
        store.execute_approved(
            "S-VOL",
            paper_engine=paper,
            current_price=100.0,
            market_data_timestamp=now,
            atr_value=5.0,
            now=now,
        )

    # Missing market_data_timestamp fails closed even when data_is_fresh=True
    s_no_ts = _sig("S-NOTS", now, size=5.0)
    store.create_proposal(
        s_no_ts,
        reference_price=100.0,
        account_equity=10_000.0,
        available_balance=10_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("S-NOTS", now=now)
    with pytest.raises(OrderValidationError, match="freshness unverified"):
        store.execute_approved(
            "S-NOTS",
            paper_engine=paper,
            current_price=100.0,
            market_data_timestamp=None,
            data_is_fresh=True,
            now=now,
        )

    # Stale market_data_timestamp (>300s) fails closed
    s_stale = _sig("S-STALE", now, size=5.0)
    store.create_proposal(
        s_stale,
        reference_price=100.0,
        account_equity=10_000.0,
        available_balance=10_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("S-STALE", now=now)
    with pytest.raises(OrderValidationError, match="stale"):
        store.execute_approved(
            "S-STALE",
            paper_engine=paper,
            current_price=100.0,
            market_data_timestamp=now - timedelta(seconds=600),
            now=now,
        )


@pytest.mark.unit
def test_sandbox_size_enforcement_and_existing_exposure(tmp_path: Path) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    submitted_calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal submitted_calls
        if req.url.path == "/v2/account":
            return httpx.Response(
                200,
                json={
                    "id": "sbx",
                    "status": "ACTIVE",
                    "cash": "10000",
                    "equity": "10000",
                    "buying_power": "10000",
                },
            )
        if req.url.path == "/v2/positions":
            # Existing exposure uses 9600 of 10000 -> only 400 exposure remaining (4.0 units @ 100)
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "ETHUSDT",
                        "qty": "96",
                        "side": "long",
                        "avg_entry_price": "100",
                        "current_price": "100",
                        "unrealized_pl": "0",
                    }
                ],
            )
        if req.method == "POST" and req.url.path == "/v2/orders":
            submitted_calls += 1
            return httpx.Response(
                200, json={"id": "o1", "symbol": "BTCUSDT", "status": "filled", "filled_qty": "4"}
            )
        return httpx.Response(404)

    broker = AlpacaBrokerAdapter(
        api_key="k",
        api_secret="s",
        paper=True,
        read_only=False,
        transport=httpx.MockTransport(handler),
    )
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    coord = SandboxExecutionCoordinator(tmp_path / "sbx.json")

    s_exp = _sig("SBX-EXP", now, size=8.0)  # exceeds remaining 4.0 exposure cap
    store.create_proposal(
        s_exp,
        reference_price=100.0,
        account_equity=10_000.0,
        available_balance=10_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SBX-EXP", mode="sandbox", now=now)

    with pytest.raises(OrderValidationError, match="exceeds permitted risk size"):
        coord.execute_approved_signal(
            "SBX-EXP",
            approval_store=store,
            broker=broker,
            current_price=100.0,
            market_data_timestamp=now,
            now=now,
        )
    assert submitted_calls == 0  # failed validation NEVER submits an order
    assert store.get("SBX-EXP").state == ReviewLifecycleState.INVALIDATED  # type: ignore[union-attr]
    broker.close()
    _ = (OrderSide, Position)
