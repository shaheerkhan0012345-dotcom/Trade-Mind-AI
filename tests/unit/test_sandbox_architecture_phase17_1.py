"""Phase 17.1 mocked unit tests for unified broker interface, capability registry, and safety."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from trademind.core.config import ExecutionSettings
from trademind.core.exceptions import BrokerAdapterError, LiveExecutionUnauthorizedError
from trademind.core.models import AssetClass, OrderRequest, OrderSide, OrderStatus, OrderType
from trademind.execution.brokers import (
    AlpacaBrokerAdapter,
    BinanceSpotTestnetAdapter,
    BrokerUnsupportedOperationError,
    CCXTBrokerAdapter,
    SandboxBrokerProtocol,
    build_sandbox_adapter,
    get_sandbox_capability,
    list_sandbox_capabilities,
)


class _MinimalCCXTClient:
    def __init__(self) -> None:
        self.sandbox = False

    def set_sandbox_mode(self, enabled: bool) -> None:
        self.sandbox = enabled

    def fetch_balance(self) -> dict[str, Any]:
        return {"USDT": {"free": 1000.0, "total": 1000.0}}

    def create_order(
        self,
        symbol: str,
        type: str,
        side: str,
        amount: float,
        price: float | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {"id": "ccxt-1", "status": "closed", "filled": amount, "average": price or 100.0}

    def fetch_order(self, id: str, symbol: str | None = None) -> dict[str, Any]:
        return {"id": id, "status": "closed", "filled": 0.1}

    def cancel_order(self, id: str, symbol: str | None = None) -> dict[str, Any]:
        return {"id": id, "status": "canceled"}


@pytest.mark.unit
def test_protocol_compliance_and_capability_registry() -> None:
    alpaca = AlpacaBrokerAdapter(
        api_key="ak",
        api_secret="as",
        paper=True,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"status": "ACTIVE"})),
    )
    binance_tn = BinanceSpotTestnetAdapter(
        api_key="bk",
        api_secret="bs",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"canTrade": True})),
    )
    ccxt = CCXTBrokerAdapter(_MinimalCCXTClient(), sandbox=True)

    assert isinstance(alpaca, SandboxBrokerProtocol)
    assert isinstance(binance_tn, SandboxBrokerProtocol)
    assert isinstance(ccxt, SandboxBrokerProtocol)

    alpaca.disconnect()
    binance_tn.disconnect()
    ccxt.disconnect()

    caps = list_sandbox_capabilities()
    assert len(caps) >= 4
    assert AssetClass.EQUITY in get_sandbox_capability("alpaca_paper").supported_markets
    assert AssetClass.CRYPTO in get_sandbox_capability("binance_spot_testnet").supported_markets
    assert get_sandbox_capability("forex_cfd_sandbox").sandbox_available is False

    with pytest.raises(BrokerAdapterError, match="Unknown sandbox provider"):
        get_sandbox_capability("unknown_broker")


@pytest.mark.unit
def test_sandbox_config_credentials_and_live_endpoint_rejection() -> None:
    # Defaults preserve paper mode & live disabled
    default_cfg = ExecutionSettings()
    assert default_cfg.mode == "paper"
    assert default_cfg.live_trading_enabled is False
    assert default_cfg.sandbox_enabled is False

    with pytest.raises(BrokerAdapterError, match="disabled"):
        build_sandbox_adapter(default_cfg)

    # Missing credentials rejected
    no_creds = ExecutionSettings(sandbox_enabled=True, sandbox_broker="binance_spot_testnet")
    with pytest.raises(BrokerAdapterError, match="Missing sandbox credentials"):
        build_sandbox_adapter(no_creds)

    # Unavailable FX sandbox rejected
    fx_cfg = ExecutionSettings(
        sandbox_enabled=True,
        sandbox_broker="forex_cfd_sandbox",
        sandbox_api_key=SecretStr("k"),
        sandbox_api_secret=SecretStr("s"),
    )
    with pytest.raises(BrokerAdapterError, match="no verified sandbox"):
        build_sandbox_adapter(fx_cfg)

    # Valid Binance Spot Testnet config builds adapter
    bn_cfg = ExecutionSettings(
        sandbox_enabled=True,
        sandbox_broker="binance_spot_testnet",
        sandbox_api_key=SecretStr("bk"),
        sandbox_api_secret=SecretStr("bs"),
    )
    bn_adapter = build_sandbox_adapter(bn_cfg, read_only=True)
    assert isinstance(bn_adapter, BinanceSpotTestnetAdapter)
    assert bn_adapter.is_sandbox is True
    assert bn_adapter.read_only is True
    bn_adapter.disconnect()

    # Live endpoints rejected in sandbox mode
    with pytest.raises(BrokerAdapterError, match="rejected"):
        BinanceSpotTestnetAdapter(api_key="bk", api_secret="bs", base_url="https://api.binance.com")
    with pytest.raises(BrokerAdapterError, match="rejected"):
        AlpacaBrokerAdapter(
            api_key="ak", api_secret="as", paper=True, base_url="https://api.alpaca.markets"
        )


@pytest.mark.unit
def test_mocked_binance_testnet_operations_failures_and_unsupported() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "canTrade": True,
                    "balances": [{"asset": "USDT", "free": "5000.0", "locked": "0.0"}],
                },
            )
        if path == "/api/v3/exchangeInfo":
            return httpx.Response(
                200,
                json={
                    "symbols": [
                        {
                            "symbol": "BTCUSDT",
                            "status": "TRADING",
                            "baseAsset": "BTC",
                            "quoteAsset": "USDT",
                            "orderTypes": ["MARKET", "LIMIT"],
                            "filters": [],
                        }
                    ]
                },
            )
        if path == "/api/v3/order" and req.method == "POST":
            return httpx.Response(
                200,
                json={
                    "orderId": 101,
                    "clientOrderId": "cli-1",
                    "symbol": "BTCUSDT",
                    "status": "FILLED",
                    "origQty": "0.1",
                    "executedQty": "0.1",
                    "cummulativeQuoteQty": "9500.0",
                },
            )
        if path == "/api/v3/order" and req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "orderId": 101,
                    "clientOrderId": "cli-1",
                    "symbol": "BTCUSDT",
                    "status": "FILLED",
                    "origQty": "0.1",
                    "executedQty": "0.1",
                },
            )
        if path == "/api/v3/order" and req.method == "DELETE":
            return httpx.Response(
                200,
                json={
                    "orderId": 101,
                    "clientOrderId": "cli-1",
                    "symbol": "BTCUSDT",
                    "status": "CANCELED",
                    "origQty": "0.1",
                    "executedQty": "0.0",
                },
            )
        if path in ("/api/v3/openOrders", "/api/v3/allOrders"):
            return httpx.Response(
                200,
                json=[
                    {
                        "orderId": 101,
                        "clientOrderId": "cli-1",
                        "symbol": "BTCUSDT",
                        "status": "FILLED",
                        "origQty": "0.1",
                        "executedQty": "0.1",
                    }
                ],
            )
        if path == "/api/v3/myTrades":
            return httpx.Response(
                200, json=[{"id": 1, "symbol": "BTCUSDT", "price": "95000.0", "qty": "0.1"}]
            )
        return httpx.Response(404)

    ro = BinanceSpotTestnetAdapter(
        api_key="bk", api_secret="bs", read_only=True, transport=httpx.MockTransport(handler)
    )
    assert ro.validate_auth() is True
    assert ro.get_balance()["USDT"] == 5000.0
    assert ro.get_positions() == []
    assert ro.get_market_info("BTCUSDT")["status"] == "TRADING"
    with pytest.raises(LiveExecutionUnauthorizedError):
        ro.submit_order(
            OrderRequest(
                client_order_id="cli-1",
                symbol="BTCUSDT",
                side=OrderSide.BUY,
                order_type=OrderType.MARKET,
                quantity=0.1,
            )
        )
    ro.disconnect()

    rw = BinanceSpotTestnetAdapter(
        api_key="bk", api_secret="bs", read_only=False, transport=httpx.MockTransport(handler)
    )
    res = rw.submit_order(
        OrderRequest(
            client_order_id="cli-1",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=0.1,
        )
    )
    assert res.status == OrderStatus.FILLED
    assert rw.is_sandbox is True
    assert rw.get_order_status("101", symbol="BTCUSDT").order_id == "101"
    assert rw.cancel_order("101", symbol="BTCUSDT").status == OrderStatus.CANCELLED
    assert len(rw.get_open_orders(symbol="BTCUSDT")) == 1
    assert len(rw.get_order_history(symbol="BTCUSDT")) == 1
    assert len(rw.get_fills(symbol="BTCUSDT")) == 1
    rw.disconnect()

    # Connection failure mapped to BrokerAdapterError
    def fail_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down", request=req)

    failing = BinanceSpotTestnetAdapter(
        api_key="bk", api_secret="bs", transport=httpx.MockTransport(fail_handler)
    )
    assert failing.validate_auth() is False
    with pytest.raises(BrokerAdapterError, match="connection error"):
        failing.connect()
    failing.disconnect()

    # Unsupported operation on minimal CCXT client
    ccxt = CCXTBrokerAdapter(_MinimalCCXTClient(), sandbox=True)
    with pytest.raises(BrokerUnsupportedOperationError):
        ccxt.get_fills()
    ccxt.disconnect()
