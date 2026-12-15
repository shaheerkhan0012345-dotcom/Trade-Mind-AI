"""Phase 17.3 mocked unit tests for SandboxExecutionCoordinator order placement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from trademind.core.config import ExecutionSettings, Settings
from trademind.core.exceptions import (
    BrokerAdapterError,
    LiveExecutionUnauthorizedError,
    OrderValidationError,
    PaperTradingError,
)
from trademind.core.models import AssetClass, OrderStatus, OrderType, Timeframe
from trademind.execution.approval import ApprovalWorkflowStore, ReviewLifecycleState
from trademind.execution.brokers import AlpacaBrokerAdapter, BinanceSpotTestnetAdapter
from trademind.execution.sandbox import SandboxExecutionCoordinator
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def _sig(
    sid: str,
    *,
    symbol: str = "BTCUSDT",
    market: AssetClass = AssetClass.CRYPTO,
    entry: float = 95000.0,
    stop: float = 94000.0,
    tp1: float = 97000.0,
    size: float = 0.05,
    direction: TradeDecision = TradeDecision.LONG,
    now: datetime,
    expiry_h: float = 4.0,
) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=sid,
        asset=symbol,
        exchange_or_provider="binance_spot_testnet"
        if market == AssetClass.CRYPTO
        else "alpaca_paper",
        market_type=market,
        direction=direction,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=entry if direction != TradeDecision.NO_TRADE else None,
        stop_loss=stop if direction != TradeDecision.NO_TRADE else None,
        take_profit_1=tp1 if direction != TradeDecision.NO_TRADE else None,
        risk_reward=2.0 if direction != TradeDecision.NO_TRADE else None,
        position_size=size if direction != TradeDecision.NO_TRADE else 0.0,
        risk_amount=50.0 if direction != TradeDecision.NO_TRADE else 0.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=expiry_h),
        confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )


def _binance_mock(
    *, usdt_free: str = "50000.0", timeout_submit: bool = False
) -> BinanceSpotTestnetAdapter:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "canTrade": True,
                    "balances": [{"asset": "USDT", "free": usdt_free, "locked": "0.0"}],
                },
            )
        if req.url.path == "/api/v3/order" and req.method == "POST":
            if timeout_submit:
                raise httpx.ReadTimeout("simulated timeout", request=req)
            return httpx.Response(
                200,
                json={
                    "orderId": 777,
                    "clientOrderId": "cli",
                    "symbol": "BTCUSDT",
                    "status": "NEW",
                    "origQty": "0.05",
                    "executedQty": "0.0",
                },
            )
        if req.url.path == "/api/v3/order" and req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "orderId": 777,
                    "clientOrderId": "cli",
                    "symbol": "BTCUSDT",
                    "status": "FILLED",
                    "origQty": "0.05",
                    "executedQty": "0.05",
                    "cummulativeQuoteQty": "4750.0",
                },
            )
        return httpx.Response(404)

    return BinanceSpotTestnetAdapter(
        api_key="bk",
        api_secret="bs",
        read_only=False,
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.unit
def test_valid_sandbox_orders_and_duplicate_protection(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    coord = SandboxExecutionCoordinator(tmp_path / "sandbox_orders.json")
    settings = Settings(_env_file=None)

    # 1. Valid Binance Spot Testnet MARKET order
    bn = _binance_mock()
    store.create_proposal(
        _sig("SIG-BN-1", now=now),
        reference_price=95000.0,
        account_equity=50_000.0,
        available_balance=50_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-BN-1", mode="sandbox", now=now)
    rec = coord.execute_approved_signal(
        "SIG-BN-1",
        approval_store=store,
        broker=bn,
        current_price=95000.0,
        market_data_timestamp=now,
        order_type=OrderType.MARKET,
        settings=settings,
        now=now,
    )
    assert rec.order_id == "777"
    assert rec.status == OrderStatus.FILLED
    assert rec.filled_quantity == 0.05
    assert store.get("SIG-BN-1").state == ReviewLifecycleState.EXECUTED  # type: ignore[union-attr]

    # Duplicate blocked
    with pytest.raises(OrderValidationError, match="Duplicate"):
        coord.execute_approved_signal(
            "SIG-BN-1",
            approval_store=store,
            broker=bn,
            current_price=95000.0,
            market_data_timestamp=now,
            settings=settings,
            now=now,
        )
    bn.disconnect()

    # 2. Valid Alpaca Paper LIMIT order
    def alpaca_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v2/account":
            return httpx.Response(
                200,
                json={
                    "id": "a1",
                    "status": "ACTIVE",
                    "currency": "USD",
                    "cash": "100000",
                    "buying_power": "100000",
                    "equity": "100000",
                },
            )
        if req.url.path == "/v2/positions":
            return httpx.Response(200, json=[])
        if req.url.path == "/v2/orders" and req.method == "POST":
            return httpx.Response(
                200,
                json={
                    "id": "alp-1",
                    "client_order_id": "SIG-ALP-1",
                    "symbol": "AAPL",
                    "status": "new",
                    "filled_qty": "0",
                },
            )
        if req.url.path == "/v2/orders/alp-1" and req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": "alp-1",
                    "client_order_id": "SIG-ALP-1",
                    "symbol": "AAPL",
                    "status": "filled",
                    "filled_qty": "5",
                    "filled_avg_price": "200.0",
                },
            )
        return httpx.Response(404)

    alp = AlpacaBrokerAdapter(
        api_key="ak",
        api_secret="as",
        paper=True,
        read_only=False,
        transport=httpx.MockTransport(alpaca_handler),
    )
    store.create_proposal(
        _sig(
            "SIG-ALP-1",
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
    store.approve("SIG-ALP-1", mode="sandbox", now=now)
    rec_alp = coord.execute_approved_signal(
        "SIG-ALP-1",
        approval_store=store,
        broker=alp,
        current_price=200.0,
        market_data_timestamp=now,
        order_type=OrderType.LIMIT,
        settings=settings,
        now=now,
    )
    assert rec_alp.order_id == "alp-1"
    assert rec_alp.status == OrderStatus.FILLED
    alp.disconnect()


@pytest.mark.unit
def test_sandbox_order_rejections_timeouts_and_safety(tmp_path: Path) -> None:
    now = datetime.now(tz=UTC)
    store = ApprovalWorkflowStore(tmp_path / "approvals.json")
    coord = SandboxExecutionCoordinator(tmp_path / "sandbox_orders.json")
    settings = Settings(_env_file=None)
    bn = _binance_mock()

    # NO_TRADE cannot create proposal
    with pytest.raises(OrderValidationError, match="NO_TRADE"):
        store.create_proposal(
            _sig("SIG-NT", direction=TradeDecision.NO_TRADE, now=now),
            reference_price=95000.0,
            account_equity=50_000.0,
            available_balance=50_000.0,
            data_freshness="fresh_verified",
            now=now,
        )

    # Missing approval rejected
    store.create_proposal(
        _sig("SIG-UNAPP", now=now),
        reference_price=95000.0,
        account_equity=50_000.0,
        available_balance=50_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    with pytest.raises(OrderValidationError, match="not APPROVED"):
        coord.execute_approved_signal(
            "SIG-UNAPP",
            approval_store=store,
            broker=bn,
            current_price=95000.0,
            market_data_timestamp=now,
            settings=settings,
            now=now,
        )

    # Unsupported order type (STOP on Binance Spot Testnet) rejected
    store.approve("SIG-UNAPP", mode="sandbox", now=now)
    with pytest.raises(OrderValidationError, match="does not support order type"):
        coord.execute_approved_signal(
            "SIG-UNAPP",
            approval_store=store,
            broker=bn,
            current_price=95000.0,
            market_data_timestamp=now,
            order_type=OrderType.STOP,
            settings=settings,
            now=now,
        )

    # Expired signal rejected
    store.create_proposal(
        _sig("SIG-EXP", now=now + timedelta(minutes=1), expiry_h=0.1),
        reference_price=95000.0,
        account_equity=50_000.0,
        available_balance=50_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-EXP", mode="sandbox", now=now)
    with pytest.raises(OrderValidationError, match="expired"):
        coord.execute_approved_signal(
            "SIG-EXP",
            approval_store=store,
            broker=bn,
            current_price=95000.0,
            market_data_timestamp=now + timedelta(hours=1),
            settings=settings,
            now=now + timedelta(hours=1),
        )

    # Modified proposal rejected
    prop_mod = store.create_proposal(
        _sig("SIG-MOD", now=now + timedelta(minutes=2)),
        reference_price=95000.0,
        account_equity=50_000.0,
        available_balance=50_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-MOD", mode="sandbox", now=now)
    store._proposals["SIG-MOD"] = store.get("SIG-MOD").model_copy(  # type: ignore[union-attr]
        update={"proposed_order": prop_mod.proposed_order.model_copy(update={"position_size": 0.2})}
    )
    with pytest.raises(OrderValidationError, match="modified"):
        coord.execute_approved_signal(
            "SIG-MOD",
            approval_store=store,
            broker=bn,
            current_price=95000.0,
            market_data_timestamp=now,
            settings=settings,
            now=now,
        )

    # Invalid quantity (below min_order_size) rejected
    store.create_proposal(
        _sig("SIG-QTY", size=0.00001, now=now + timedelta(minutes=3)),
        reference_price=95000.0,
        account_equity=50_000.0,
        available_balance=50_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-QTY", mode="sandbox", now=now)
    with pytest.raises(OrderValidationError, match="below minimum"):
        coord.execute_approved_signal(
            "SIG-QTY",
            approval_store=store,
            broker=bn,
            current_price=95000.0,
            market_data_timestamp=now,
            settings=settings,
            now=now,
        )

    # Insufficient balance rejected (either by risk sizing cap or buying power check)
    bn_low = _binance_mock(usdt_free="100.0")
    store.create_proposal(
        _sig("SIG-LOW", size=0.05, now=now + timedelta(minutes=4)),
        reference_price=95000.0,
        account_equity=50_000.0,
        available_balance=50_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-LOW", mode="sandbox", now=now)
    with pytest.raises((OrderValidationError, PaperTradingError)):
        coord.execute_approved_signal(
            "SIG-LOW",
            approval_store=store,
            broker=bn_low,
            current_price=95000.0,
            market_data_timestamp=now,
            settings=settings,
            now=now,
        )
    bn_low.disconnect()

    # Provider timeout persists pending/rejected record and prevents blind retry
    bn_to = _binance_mock(timeout_submit=True)
    store.create_proposal(
        _sig("SIG-TO", now=now + timedelta(minutes=5)),
        reference_price=95000.0,
        account_equity=50_000.0,
        available_balance=50_000.0,
        data_freshness="fresh_verified",
        now=now,
    )
    store.approve("SIG-TO", mode="sandbox", now=now)
    with pytest.raises(BrokerAdapterError):
        coord.execute_approved_signal(
            "SIG-TO",
            approval_store=store,
            broker=bn_to,
            current_price=95000.0,
            market_data_timestamp=now,
            settings=settings,
            now=now,
        )
    assert coord.get_order("SIG-TO") is not None
    bn_to.disconnect()

    # Attempted live settings blocked
    live_cfg = Settings(
        _env_file=None, execution=ExecutionSettings(mode="live", live_trading_enabled=True)
    )
    with pytest.raises(LiveExecutionUnauthorizedError):
        coord.execute_approved_signal(
            "SIG-UNAPP",
            approval_store=store,
            broker=bn,
            current_price=95000.0,
            market_data_timestamp=now,
            settings=live_cfg,
            now=now,
        )
    bn.disconnect()
