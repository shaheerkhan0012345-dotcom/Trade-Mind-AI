"""Alpaca Trading API v2 broker adapter (paper by default, read-only by default)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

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

_ALPACA_STATUS_MAP: dict[str, OrderStatus] = {
    "new": OrderStatus.SUBMITTED,
    "accepted": OrderStatus.SUBMITTED,
    "pending_new": OrderStatus.PENDING,
    "filled": OrderStatus.FILLED,
    "partially_filled": OrderStatus.PARTIALLY_FILLED,
    "canceled": OrderStatus.CANCELLED,
    "expired": OrderStatus.CANCELLED,
    "rejected": OrderStatus.REJECTED,
}


class AlpacaBrokerAdapter:
    """Alpaca Trading API v2 adapter implementing BrokerAdapter protocol."""

    def __init__(
        self,
        *,
        api_key: str,
        api_secret: str,
        paper: bool = True,
        read_only: bool = True,
        supports_short_selling: bool = False,
        supports_margin: bool = False,
        base_url: str | None = None,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip() or not api_secret.strip():
            raise BrokerAdapterError("Alpaca adapter requires non-empty api_key and api_secret.")
        self.paper = paper
        self.read_only = read_only
        self.is_sandbox = paper
        self.capabilities = BrokerCapabilities(
            supports_short_selling=supports_short_selling,
            supports_margin=supports_margin,
            short_margin_requirement=0.5 if supports_margin else 1.0,
        )
        resolved_url = base_url or (
            "https://paper-api.alpaca.markets" if paper else "https://api.alpaca.markets"
        )
        if paper and "paper-api.alpaca.markets" not in resolved_url and base_url is None:
            raise BrokerAdapterError("Sandbox mode requires Alpaca paper-api URL.")
        self._client = httpx.Client(
            base_url=resolved_url,
            timeout=timeout_seconds,
            headers={
                "APCA-API-KEY-ID": api_key,
                "APCA-API-SECRET-KEY": api_secret,
                "Accept": "application/json",
            },
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            resp = self._client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise BrokerAdapterError(
                f"Alpaca {method} {path} timed out.", context={"path": path}
            ) from exc
        except httpx.HTTPError as exc:
            raise BrokerAdapterError(
                f"Alpaca {method} {path} network error: {exc}", context={"path": path}
            ) from exc

        if resp.status_code in (401, 403):
            raise BrokerAdapterError(
                f"Alpaca authentication failed (HTTP {resp.status_code}).",
                context={"status_code": resp.status_code, "path": path},
            )
        if resp.status_code == 429:
            raise BrokerAdapterError(
                "Alpaca rate limit exceeded (HTTP 429).",
                context={"status_code": 429, "path": path},
            )
        if resp.status_code >= 400:
            raise BrokerAdapterError(
                f"Alpaca {method} {path} failed with HTTP {resp.status_code}.",
                context={"status_code": resp.status_code, "path": path},
            )
        return resp.json()

    def connect(self) -> dict[str, Any]:
        """Verify Alpaca connectivity and return normalized account metadata."""
        return self.get_account()

    def get_account(self) -> dict[str, Any]:
        """Fetch full account metadata from GET /v2/account."""
        data = self._request("GET", "/v2/account")
        return {
            "broker": "alpaca",
            "environment": "sandbox_paper" if self.paper else "live",
            "account_id": str(data.get("id", "")),
            "status": str(data.get("status", "UNKNOWN")),
            "currency": str(data.get("currency", "USD")),
            "cash": float(data.get("cash", 0.0)),
            "equity": float(data.get("equity", 0.0)),
            "buying_power": float(data.get("buying_power", 0.0)),
            "trading_blocked": bool(data.get("trading_blocked", False)),
        }

    def get_balance(self) -> dict[str, float]:
        """Standardized balance alias."""
        return self.get_account_balance()

    def get_market_status(self) -> dict[str, Any]:
        """Fetch US equity market clock from GET /v2/clock."""
        data = self._request("GET", "/v2/clock")
        return {
            "is_open": bool(data.get("is_open", False)),
            "timestamp": data.get("timestamp"),
            "next_open": data.get("next_open"),
            "next_close": data.get("next_close"),
        }

    def get_account_balance(self) -> dict[str, float]:
        """Fetch account cash, equity, and buying power from GET /v2/account."""
        data = self._request("GET", "/v2/account")
        return {
            "cash": float(data.get("cash", 0.0)),
            "equity": float(data.get("equity", 0.0)),
            "buying_power": float(data.get("buying_power", 0.0)),
        }

    def get_positions(self) -> list[Position]:
        """Fetch open positions from GET /v2/positions."""
        rows = self._request("GET", "/v2/positions")
        now = datetime.now(tz=UTC)
        positions: list[Position] = []
        for row in rows:
            qty = abs(float(row["qty"]))
            side = (
                OrderSide.BUY if str(row.get("side", "long")).lower() == "long" else OrderSide.SELL
            )
            positions.append(
                Position(
                    symbol=str(row["symbol"]),
                    side=side,
                    quantity=qty,
                    entry_price=float(row["avg_entry_price"]),
                    current_price=float(row["current_price"]) if row.get("current_price") else None,
                    unrealized_pnl=float(row.get("unrealized_pl", 0.0)),
                    opened_at=now,
                )
            )
        return positions

    def submit_order(self, order: OrderRequest) -> OrderResult:
        """Submit order via POST /v2/orders (blocked when read_only=True)."""
        if self.read_only:
            raise LiveExecutionUnauthorizedError(
                "AlpacaBrokerAdapter is in read_only mode; order submission blocked."
            )
        payload: dict[str, Any] = {
            "symbol": order.symbol,
            "qty": str(order.quantity),
            "side": order.side.value,
            "type": order.order_type.value,
            "time_in_force": "day",
            "client_order_id": order.client_order_id,
        }
        if order.limit_price is not None:
            if order.order_type == OrderType.STOP:
                payload["stop_price"] = str(order.limit_price)
            else:
                payload["limit_price"] = str(order.limit_price)
        if order.stop_loss is not None and order.take_profit is not None:
            payload["order_class"] = "bracket"
            payload["take_profit"] = {"limit_price": str(order.take_profit)}
            payload["stop_loss"] = {"stop_price": str(order.stop_loss)}

        data = self._request("POST", "/v2/orders", json=payload)
        return OrderResult(
            order_id=str(data["id"]),
            client_order_id=str(data.get("client_order_id", order.client_order_id)),
            symbol=str(data["symbol"]),
            status=_ALPACA_STATUS_MAP.get(
                str(data.get("status", "")).lower(), OrderStatus.SUBMITTED
            ),
            filled_quantity=float(data.get("filled_qty") or 0.0),
            average_fill_price=(
                float(data["filled_avg_price"]) if data.get("filled_avg_price") else None
            ),
            timestamp=datetime.now(tz=UTC),
        )

    def get_order_status(self, order_id: str) -> OrderResult:
        """Verify order status via GET /v2/orders/{order_id}."""
        data = self._request("GET", f"/v2/orders/{order_id}")
        return OrderResult(
            order_id=str(data["id"]),
            client_order_id=str(data.get("client_order_id", "")),
            symbol=str(data["symbol"]),
            status=_ALPACA_STATUS_MAP.get(str(data.get("status", "")).lower(), OrderStatus.PENDING),
            filled_quantity=float(data.get("filled_qty") or 0.0),
            average_fill_price=(
                float(data["filled_avg_price"]) if data.get("filled_avg_price") else None
            ),
            timestamp=datetime.now(tz=UTC),
        )

    def cancel_order(self, order_id: str) -> OrderResult:
        """Cancel order via DELETE /v2/orders/{order_id}."""
        if self.read_only:
            raise LiveExecutionUnauthorizedError(
                "AlpacaBrokerAdapter is in read_only mode; order cancellation blocked."
            )
        try:
            resp = self._client.delete(f"/v2/orders/{order_id}")
        except httpx.TimeoutException as exc:
            raise BrokerAdapterError(
                f"Alpaca DELETE /v2/orders/{order_id} timed out.", context={"order_id": order_id}
            ) from exc
        if resp.status_code >= 400:
            raise BrokerAdapterError(
                f"Alpaca DELETE /v2/orders/{order_id} failed with HTTP {resp.status_code}.",
                context={"order_id": order_id},
            )
        return OrderResult(
            order_id=order_id,
            client_order_id="",
            symbol="",
            status=OrderStatus.CANCELLED,
            filled_quantity=0.0,
            timestamp=datetime.now(tz=UTC),
            message="Order cancellation requested",
        )
