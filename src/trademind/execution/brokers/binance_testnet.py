"""Binance Spot Testnet adapter (https://testnet.binance.vision, fail-closed)."""

from __future__ import annotations

import hashlib
import hmac
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx

from trademind.core.exceptions import BrokerAdapterError, LiveExecutionUnauthorizedError
from trademind.core.models import (
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
)
from trademind.execution.live.executor import BrokerCapabilities

_VERIFIED_BINANCE_TESTNET_HOSTS = frozenset({"testnet.binance.vision"})

_BINANCE_STATUS_MAP: dict[str, OrderStatus] = {
    "NEW": OrderStatus.SUBMITTED,
    "PARTIALLY_FILLED": OrderStatus.PARTIALLY_FILLED,
    "FILLED": OrderStatus.FILLED,
    "CANCELED": OrderStatus.CANCELLED,
    "PENDING_CANCEL": OrderStatus.CANCEL_REQUESTED,
    "REJECTED": OrderStatus.REJECTED,
    "EXPIRED": OrderStatus.EXPIRED,
}


def validate_binance_testnet_endpoint(url: str) -> str:
    """Validate Binance Spot Testnet URL against strict allowlist; reject production URLs."""
    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.fragment:
        raise BrokerAdapterError(
            "Invalid or insecure Binance Testnet URL; HTTPS host required.",
            context={"url": url},
        )
    host = parsed.hostname.lower()
    if host not in _VERIFIED_BINANCE_TESTNET_HOSTS:
        raise BrokerAdapterError(
            "Sandbox mode rejected non-testnet or production Binance endpoint.",
            context={"url": url, "host": host},
        )
    return f"https://{host}"


class BinanceSpotTestnetAdapter:
    """Fail-closed Binance Spot Testnet adapter implementing SandboxBrokerProtocol."""

    def __init__(
        self,
        *,
        api_key: str,
        api_secret: str,
        base_url: str = "https://testnet.binance.vision",
        read_only: bool = True,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip() or not api_secret.strip():
            raise BrokerAdapterError(
                "Binance Spot Testnet adapter requires non-empty api_key and api_secret."
            )
        self.base_url = validate_binance_testnet_endpoint(base_url)
        self.is_sandbox = True
        self.read_only = read_only
        self._api_key = api_key.strip()
        self._api_secret = api_secret.strip()
        self.capabilities = BrokerCapabilities(
            supports_short_selling=False,
            supports_margin=False,
            short_margin_requirement=1.0,
        )
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout_seconds,
            headers={"X-MBX-APIKEY": self._api_key},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def disconnect(self) -> None:
        self.close()

    def _signed_request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> Any:
        payload = dict(params or {})
        payload["timestamp"] = int(time.time() * 1000)
        query = urlencode(payload)
        sig = hmac.new(
            self._api_secret.encode("utf-8"),
            query.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        full_query = f"{query}&signature={sig}"
        try:
            resp = self._client.request(method, f"{path}?{full_query}")
        except httpx.HTTPError as exc:
            raise BrokerAdapterError(f"Binance Testnet connection error: {exc}") from exc
        if resp.status_code >= 400:
            raise BrokerAdapterError(f"Binance Testnet HTTP {resp.status_code}: {resp.text[:240]}")
        return resp.json()

    def validate_auth(self) -> bool:
        try:
            acct = self.get_account()
            return bool(acct.get("canTrade", True))
        except BrokerAdapterError:
            return False

    def connect(self) -> dict[str, Any]:
        return self.get_account()

    def get_account(self) -> dict[str, Any]:
        data = self._signed_request("GET", "/api/v3/account")
        balances = {
            b["asset"]: float(b.get("free", 0.0))
            for b in data.get("balances", [])
            if float(b.get("free", 0.0)) > 0 or float(b.get("locked", 0.0)) > 0
        }
        return {
            "broker": "binance_spot_testnet",
            "environment": "sandbox",
            "canTrade": bool(data.get("canTrade", True)),
            "balances": balances,
        }

    def get_balance(self) -> dict[str, float]:
        acct = self.get_account()
        return dict(acct["balances"])

    def get_positions(self) -> list[Position]:
        # Spot balances are non-leveraged asset holdings; no margin/short positions exist
        return []

    def get_market_info(self, symbol: str) -> dict[str, Any]:
        clean = symbol.strip().upper()
        try:
            resp = self._client.get("/api/v3/exchangeInfo", params={"symbol": clean})
        except httpx.HTTPError as exc:
            raise BrokerAdapterError(f"Binance Testnet market info error: {exc}") from exc
        if resp.status_code >= 400:
            raise BrokerAdapterError(
                f"Binance Testnet exchangeInfo HTTP {resp.status_code}: {resp.text[:240]}"
            )
        data = resp.json()
        symbols = data.get("symbols", [])
        if not symbols:
            raise BrokerAdapterError(f"Symbol {clean} not found on Binance Spot Testnet.")
        sym_info = symbols[0]
        return {
            "symbol": sym_info.get("symbol", clean),
            "status": sym_info.get("status", "UNKNOWN"),
            "baseAsset": sym_info.get("baseAsset"),
            "quoteAsset": sym_info.get("quoteAsset"),
            "orderTypes": sym_info.get("orderTypes", []),
            "filters": sym_info.get("filters", []),
        }

    def _map_order(self, raw: dict[str, Any]) -> OrderResult:
        status = _BINANCE_STATUS_MAP.get(str(raw.get("status", "")).upper(), OrderStatus.SUBMITTED)
        qty = float(raw.get("origQty", 0.0) or 0.0)
        filled = float(raw.get("executedQty", 0.0) or 0.0)
        cumm_quote = float(raw.get("cummulativeQuoteQty", 0.0) or 0.0)
        avg_px = (cumm_quote / filled) if filled > 0 and cumm_quote > 0 else None
        return OrderResult(
            order_id=str(raw.get("orderId", "")),
            client_order_id=str(raw.get("clientOrderId", "")),
            symbol=str(raw.get("symbol", "")),
            status=status,
            filled_quantity=filled,
            average_fill_price=avg_px,
            timestamp=datetime.now(tz=UTC),
            message=f"Binance Spot Testnet order (origQty={qty})",
        )

    def submit_order(self, order: OrderRequest) -> OrderResult:
        if self.read_only:
            raise LiveExecutionUnauthorizedError(
                "BinanceSpotTestnetAdapter is read_only=True; order submission blocked."
            )
        if order.side == OrderSide.SELL and not self.capabilities.supports_short_selling:
            # Spot SELL requires pre-existing asset balance; spot shorting is unsupported
            pass
        params: dict[str, Any] = {
            "symbol": order.symbol.strip().upper(),
            "side": "BUY" if order.side == OrderSide.BUY else "SELL",
            "type": "LIMIT" if order.order_type == OrderType.LIMIT else "MARKET",
            "quantity": order.quantity,
            "newClientOrderId": order.client_order_id,
        }
        if order.order_type == OrderType.LIMIT:
            if order.limit_price is None:
                raise BrokerAdapterError("LIMIT order requires limit_price.")
            params["price"] = order.limit_price
            params["timeInForce"] = "GTC"
        raw = self._signed_request("POST", "/api/v3/order", params)
        return self._map_order(raw)

    def get_order_status(self, order_id: str, *, symbol: str | None = None) -> OrderResult:
        if not symbol:
            raise BrokerAdapterError("Binance Spot Testnet get_order_status requires symbol.")
        raw = self._signed_request(
            "GET", "/api/v3/order", {"symbol": symbol.strip().upper(), "orderId": order_id}
        )
        return self._map_order(raw)

    def cancel_order(self, order_id: str, *, symbol: str | None = None) -> OrderResult:
        if self.read_only:
            raise LiveExecutionUnauthorizedError(
                "BinanceSpotTestnetAdapter is read_only=True; cancellation blocked."
            )
        if not symbol:
            raise BrokerAdapterError("Binance Spot Testnet cancel_order requires symbol.")
        raw = self._signed_request(
            "DELETE", "/api/v3/order", {"symbol": symbol.strip().upper(), "orderId": order_id}
        )
        return self._map_order(raw)

    def get_open_orders(self, *, symbol: str | None = None) -> list[OrderResult]:
        params = {"symbol": symbol.strip().upper()} if symbol else {}
        rows = self._signed_request("GET", "/api/v3/openOrders", params)
        return [self._map_order(r) for r in rows]

    def get_order_history(self, *, symbol: str | None = None, limit: int = 50) -> list[OrderResult]:
        if not symbol:
            raise BrokerAdapterError("Binance Spot Testnet get_order_history requires symbol.")
        rows = self._signed_request(
            "GET",
            "/api/v3/allOrders",
            {"symbol": symbol.strip().upper(), "limit": min(max(1, limit), 1000)},
        )
        return [self._map_order(r) for r in rows]

    def get_fills(self, *, symbol: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if not symbol:
            raise BrokerAdapterError("Binance Spot Testnet get_fills requires symbol.")
        rows = self._signed_request(
            "GET",
            "/api/v3/myTrades",
            {"symbol": symbol.strip().upper(), "limit": min(max(1, limit), 1000)},
        )
        return list(rows)
