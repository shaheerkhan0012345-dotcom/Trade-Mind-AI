"""Tests for live SELL/short validation and Binance Futures HTTP reliability."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from trademind.core.config import ExecutionSettings
from trademind.core.exceptions import (
    BrokerAdapterError,
    LiveExecutionUnauthorizedError,
    MarketDataError,
    RiskLimitExceededError,
)
from trademind.core.models import (
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    Position,
)
from trademind.execution.live import (
    AuthorizedLiveExecutor,
    BrokerCapabilities,
    LiveExecutionPermissions,
)
from trademind.intelligence.market_data import BinanceAdapter


class _MockLiveBroker:
    def __init__(
        self,
        *,
        balance: dict[str, float] | None = None,
        positions: list[Position] | None = None,
        fail_submit: bool = False,
    ) -> None:
        self._balance = (
            balance
            if balance is not None
            else {"cash": 50_000.0, "equity": 50_000.0, "buying_power": 50_000.0}
        )
        self._positions = positions or []
        self._fail_submit = fail_submit

    def get_account_balance(self) -> dict[str, float]:
        return self._balance

    def get_positions(self) -> list[Position]:
        return self._positions

    def submit_order(self, order: OrderRequest) -> OrderResult:
        if self._fail_submit:
            raise BrokerAdapterError("Broker connection dropped during submission")
        return OrderResult(
            order_id="ord-live-1",
            client_order_id=order.client_order_id,
            symbol=order.symbol,
            status=OrderStatus.FILLED,
            filled_quantity=order.quantity,
            average_fill_price=100.0,
            timestamp=datetime.now(tz=UTC),
        )

    def get_order_status(self, order_id: str) -> OrderResult:
        return OrderResult(
            order_id=order_id,
            client_order_id="cid",
            symbol="AAPL",
            status=OrderStatus.FILLED,
            filled_quantity=10.0,
            average_fill_price=100.0,
            timestamp=datetime.now(tz=UTC),
        )


@pytest.mark.unit
def test_live_sell_existing_long_vs_short_selling_validation() -> None:
    settings = ExecutionSettings(mode="live", live_trading_enabled=True)
    now = datetime.now(tz=UTC)

    # 1. Selling existing long position at max_open_positions succeeds even without shorting
    existing_long = Position(
        symbol="AAPL",
        side=OrderSide.BUY,
        quantity=10.0,
        entry_price=95.0,
        opened_at=now,
    )
    broker_long = _MockLiveBroker(positions=[existing_long])
    perms_no_short = LiveExecutionPermissions(
        explicit_user_authorization=True,
        allow_live_orders=True,
        allow_short_selling=False,
        max_open_positions=1,
    )
    ex_long = AuthorizedLiveExecutor(
        broker=broker_long,
        settings=settings,
        permissions=perms_no_short,
        capabilities=BrokerCapabilities(supports_short_selling=False),
    )
    sell_long = OrderRequest(
        client_order_id="sell-long-1",
        symbol="AAPL",
        side=OrderSide.SELL,
        quantity=10.0,
        stop_loss=90.0,
    )
    res = ex_long.submit_order(sell_long, reference_price=100.0, user_confirmed=True)
    assert res.status == OrderStatus.FILLED

    # 2. Opening a new short when broker does not support shorting -> rejected
    broker_empty = _MockLiveBroker(positions=[])
    ex_no_broker_short = AuthorizedLiveExecutor(
        broker=broker_empty,
        settings=settings,
        permissions=LiveExecutionPermissions(
            explicit_user_authorization=True,
            allow_live_orders=True,
            allow_short_selling=True,
        ),
        capabilities=BrokerCapabilities(supports_short_selling=False),
    )
    short_order = OrderRequest(
        client_order_id="short-1",
        symbol="AAPL",
        side=OrderSide.SELL,
        quantity=10.0,
        stop_loss=105.0,
    )
    with pytest.raises(LiveExecutionUnauthorizedError, match="does not support short selling"):
        ex_no_broker_short.submit_order(short_order, reference_price=100.0, user_confirmed=True)

    # 3. Opening a new short when permissions disallow shorting -> rejected
    ex_no_perm_short = AuthorizedLiveExecutor(
        broker=broker_empty,
        settings=settings,
        permissions=LiveExecutionPermissions(
            explicit_user_authorization=True,
            allow_live_orders=True,
            allow_short_selling=False,
        ),
        capabilities=BrokerCapabilities(supports_short_selling=True),
    )
    with pytest.raises(LiveExecutionUnauthorizedError, match="Short selling is disabled"):
        ex_no_perm_short.submit_order(short_order, reference_price=100.0, user_confirmed=True)

    # 4. Short order with insufficient margin -> rejected
    broker_low_margin = _MockLiveBroker(
        balance={"cash": 500.0, "equity": 500.0, "buying_power": 500.0}
    )
    ex_low_margin = AuthorizedLiveExecutor(
        broker=broker_low_margin,
        settings=settings,
        permissions=LiveExecutionPermissions(
            explicit_user_authorization=True,
            allow_live_orders=True,
            allow_short_selling=True,
        ),
        capabilities=BrokerCapabilities(supports_short_selling=True, short_margin_requirement=1.0),
    )
    with pytest.raises(RiskLimitExceededError, match="Insufficient margin/collateral"):
        ex_low_margin.submit_order(short_order, reference_price=100.0, user_confirmed=True)

    # 5. Valid authorized short order with sufficient margin -> succeeds
    ex_valid_short = AuthorizedLiveExecutor(
        broker=broker_empty,
        settings=settings,
        permissions=LiveExecutionPermissions(
            explicit_user_authorization=True,
            allow_live_orders=True,
            allow_short_selling=True,
        ),
        capabilities=BrokerCapabilities(supports_short_selling=True, short_margin_requirement=0.5),
    )
    res_short = ex_valid_short.submit_order(short_order, reference_price=100.0, user_confirmed=True)
    assert res_short.status == OrderStatus.FILLED

    # 6. Missing balance fields -> BrokerAdapterError; failed submit -> UNCERTAIN audit entry
    ex_bad_bal = AuthorizedLiveExecutor(
        broker=_MockLiveBroker(balance={"cash": 100.0}),
        settings=settings,
        permissions=perms_no_short,
    )
    with pytest.raises(BrokerAdapterError, match="missing required fields"):
        ex_bad_bal.submit_order(sell_long, reference_price=100.0, user_confirmed=True)

    ex_uncertain = AuthorizedLiveExecutor(
        broker=_MockLiveBroker(positions=[existing_long], fail_submit=True),
        settings=settings,
        permissions=perms_no_short,
    )
    with pytest.raises(BrokerAdapterError):
        ex_uncertain.submit_order(sell_long, reference_price=100.0, user_confirmed=True)
    assert ex_uncertain.audit_log[-1].outcome == "UNCERTAIN"


@pytest.mark.unit
def test_binance_futures_uses_shared_http_retry_and_validation() -> None:
    now_ms = int(datetime.now(tz=UTC).timestamp() * 1000)
    attempts = {"oi": 0, "bad": 0}

    def handler_retry_ok(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/fapi/v1/openInterest":
            attempts["oi"] += 1
            if attempts["oi"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0.01"})
            return httpx.Response(
                200,
                json={"symbol": "BTCUSDT", "openInterest": "91000.5", "time": now_ms},
                headers={"X-MBX-USED-WEIGHT-1M": "5"},
            )
        if req.url.path == "/fapi/v1/fundingRate":
            return httpx.Response(200, json=[{"symbol": "BTCUSDT", "fundingRate": "0.00015"}])
        if req.url.path == "/api/v3/ticker/24hr":
            return httpx.Response(
                200,
                json={"symbol": "BTCUSDT", "lastPrice": "95000.0", "closeTime": now_ms},
            )
        return httpx.Response(404)

    adapter_ok = BinanceAdapter(max_retries=1, transport=httpx.MockTransport(handler_retry_ok))
    metrics = adapter_ok.fetch_futures_metrics("BTCUSDT")
    assert attempts["oi"] == 2
    assert metrics.open_interest == 91000.5
    assert metrics.funding_rate == 0.00015
    adapter_ok.close()

    # Permanent 400 error must NOT retry
    def handler_400(req: httpx.Request) -> httpx.Response:
        attempts["bad"] += 1
        return httpx.Response(400, json={"code": -1121, "msg": "Invalid symbol"})

    adapter_400 = BinanceAdapter(max_retries=2, transport=httpx.MockTransport(handler_400))
    with pytest.raises(MarketDataError, match="HTTP 400"):
        adapter_400.fetch_futures_metrics("INVALID")
    assert attempts["bad"] == 1
    adapter_400.close()

    # Timeout -> MarketDataError after retries
    def handler_timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("futures timeout")

    adapter_to = BinanceAdapter(max_retries=1, transport=httpx.MockTransport(handler_timeout))
    with pytest.raises(MarketDataError, match="timed out"):
        adapter_to.fetch_futures_metrics("BTCUSDT")
    adapter_to.close()

    # Malformed openInterest payload -> MarketDataError
    def handler_malformed(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": "field"})

    adapter_bad = BinanceAdapter(max_retries=0, transport=httpx.MockTransport(handler_malformed))
    with pytest.raises(MarketDataError, match="Unexpected Binance futures openInterest"):
        adapter_bad.fetch_futures_metrics("BTCUSDT")
    adapter_bad.close()
