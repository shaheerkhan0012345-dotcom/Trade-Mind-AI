"""Alpaca Trading API v2 broker adapter (paper by default, read-only by default)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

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
    "accepted": OrderStatus.ACCEPTED,
    "pending_new": OrderStatus.PENDING,
    "pending_cancel": OrderStatus.CANCEL_REQUESTED,
    "filled": OrderStatus.FILLED,
    "partially_filled": OrderStatus.PARTIALLY_FILLED,
    "canceled": OrderStatus.CANCELLED,
    "expired": OrderStatus.EXPIRED,
    "rejected": OrderStatus.REJECTED,
}


_VERIFIED_ALPACA_SANDBOX_HOSTS = frozenset({"paper-api.alpaca.markets"})
_VERIFIED_ALPACA_LIVE_HOSTS = frozenset({"api.alpaca.markets"})


def validate_alpaca_endpoint(url: str, *, paper: bool) -> tuple[str, bool]:
    """Validate Alpaca endpoint URL against explicit host allowlists; fail closed."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.fragment:
        raise BrokerAdapterError(
            "Invalid or insecure Alpaca endpoint URL; HTTPS host required.",
            context={"url": url},
        )
    host = parsed.hostname.lower()
    if paper:
        if host not in _VERIFIED_ALPACA_SANDBOX_HOSTS:
            raise BrokerAdapterError(
                "Sandbox mode rejected unverified or live Alpaca endpoint.",
                context={"url": url, "host": host},
            )
        return f"https://{host}", True

    if host not in _VERIFIED_ALPACA_LIVE_HOSTS:
        raise BrokerAdapterError(
            "Live mode rejected unrecognized Alpaca endpoint.",
            context={"url": url, "host": host},
        )
    return f"https://{host}", False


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
        resolved_url = base_url or (
            "https://paper-api.alpaca.markets" if paper else "https://api.alpaca.markets"
        )
        verified_url, verified_sandbox = validate_alpaca_endpoint(resolved_url, paper=paper)
        self.paper = paper
        self.read_only = read_only
        self.base_url = verified_url
        self.is_sandbox = verified_sandbox
        self.capabilities = BrokerCapabilities(
            supports_short_selling=supports_short_selling,
            supports_margin=supports_margin,
            short_margin_requirement=0.5 if supports_margin else 1.0,
        )
        self._client = httpx.Client(
            base_url=verified_url,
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

    def get_order_status(self, order_id: str, *, symbol: str | None = None) -> OrderResult:
        """Verify order status via GET /v2/orders/{order_id}."""
        _ = symbol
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

    def cancel_order(self, order_id: str, *, symbol: str | None = None) -> OrderResult:
        """Cancel order via DELETE /v2/orders/{order_id}."""
        _ = symbol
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

    def disconnect(self) -> None:
        self.close()

    def validate_auth(self) -> bool:
        try:
            acct = self.get_account()
            return bool(acct.get("status"))
        except BrokerAdapterError:
            return False

    def get_market_info(self, symbol: str) -> dict[str, Any]:
        clean = symbol.strip().upper()
        try:
            resp = self._client.get(f"/v2/assets/{clean}")
        except httpx.TimeoutException as exc:
            raise BrokerAdapterError(f"Alpaca GET /v2/assets/{clean} timed out.") from exc
        if resp.status_code >= 400:
            raise BrokerAdapterError(
                f"Alpaca GET /v2/assets/{clean} failed with HTTP {resp.status_code}.",
                context={"symbol": clean},
            )
        return dict(resp.json())

    def get_open_orders(self, *, symbol: str | None = None) -> list[OrderResult]:
        return self.get_order_history(symbol=symbol, limit=100, status="open")

    def get_order_history(
        self, *, symbol: str | None = None, limit: int = 50, status: str = "all"
    ) -> list[OrderResult]:
        params: dict[str, Any] = {"status": status, "limit": min(max(1, limit), 500)}
        if symbol:
            params["symbols"] = symbol.strip().upper()
        try:
            resp = self._client.get("/v2/orders", params=params)
        except httpx.TimeoutException as exc:
            raise BrokerAdapterError("Alpaca GET /v2/orders timed out.") from exc
        if resp.status_code >= 400:
            raise BrokerAdapterError(f"Alpaca GET /v2/orders failed with HTTP {resp.status_code}.")
        results: list[OrderResult] = []
        for data in resp.json():
            results.append(
                OrderResult(
                    order_id=str(data["id"]),
                    client_order_id=str(data.get("client_order_id", "")),
                    symbol=str(data["symbol"]),
                    status=_ALPACA_STATUS_MAP.get(str(data["status"]).lower(), OrderStatus.PENDING),
                    filled_quantity=float(data.get("filled_qty") or 0.0),
                    average_fill_price=(
                        float(data["filled_avg_price"]) if data.get("filled_avg_price") else None
                    ),
                    timestamp=datetime.now(tz=UTC),
                )
            )
        return results

    def get_fills(self, *, symbol: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        try:
            resp = self._client.get(
                "/v2/account/activities/FILL",
                params={"page_size": min(max(1, limit), 100)},
            )
        except httpx.TimeoutException as exc:
            raise BrokerAdapterError("Alpaca GET /v2/account/activities/FILL timed out.") from exc
        if resp.status_code >= 400:
            raise BrokerAdapterError(
                f"Alpaca GET /v2/account/activities/FILL failed with HTTP {resp.status_code}."
            )
        rows = list(resp.json())
        if symbol:
            clean = symbol.strip().upper()
            rows = [r for r in rows if str(r.get("symbol", "")).upper() == clean]
        return rows
