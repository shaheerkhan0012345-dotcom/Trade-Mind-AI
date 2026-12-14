"""Optional CCXT cryptocurrency exchange adapter (sandbox & read-only by default)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol

from trademind.core.exceptions import BrokerAdapterError, LiveExecutionUnauthorizedError
from trademind.core.models import (
    OrderRequest,
    OrderResult,
    OrderStatus,
    Position,
)
from trademind.execution.live.executor import BrokerCapabilities


class CCXTClientLike(Protocol):
    """Minimal subset of a CCXT exchange client (enables safe mock injection)."""

    def set_sandbox_mode(self, enabled: bool) -> None: ...

    def fetch_balance(self) -> dict[str, Any]: ...

    def create_order(
        self,
        symbol: str,
        type: str,
        side: str,
        amount: float,
        price: float | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def fetch_order(self, id: str, symbol: str | None = None) -> dict[str, Any]: ...

    def cancel_order(self, id: str, symbol: str | None = None) -> dict[str, Any]: ...


_CCXT_STATUS_MAP: dict[str, OrderStatus] = {
    "open": OrderStatus.SUBMITTED,
    "closed": OrderStatus.FILLED,
    "canceled": OrderStatus.CANCELLED,
    "rejected": OrderStatus.REJECTED,
}


class CCXTBrokerAdapter:
    """Adapter wrapping a CCXT exchange client with sandbox and read-only safeguards."""

    def __init__(
        self,
        client: CCXTClientLike,
        *,
        sandbox: bool = True,
        read_only: bool = True,
        supports_short_selling: bool = False,
        quote_currency: str = "USDT",
    ) -> None:
        self._client = client
        self.sandbox = sandbox
        self.is_sandbox = sandbox
        self.read_only = read_only
        self.quote_currency = quote_currency
        self.capabilities = BrokerCapabilities(
            supports_short_selling=supports_short_selling,
            supports_margin=supports_short_selling,
            short_margin_requirement=1.0,
        )
        if sandbox:
            self._client.set_sandbox_mode(True)

    def connect(self) -> dict[str, Any]:
        """Verify CCXT sandbox connectivity and return account summary."""
        return self.get_account()

    def get_account(self) -> dict[str, Any]:
        """Return normalized CCXT account summary."""
        bal = self.get_account_balance()
        return {
            "broker": "ccxt",
            "environment": "sandbox" if self.sandbox else "live",
            "status": "ACTIVE",
            "currency": self.quote_currency,
            **bal,
        }

    def get_balance(self) -> dict[str, float]:
        """Standardized balance alias."""
        return self.get_account_balance()

    def get_market_status(self) -> dict[str, Any]:
        """Crypto spot/perp exchanges operate 24/7."""
        return {"is_open": True, "schedule": "24/7"}

    def get_account_balance(self) -> dict[str, float]:
        try:
            bal = self._client.fetch_balance()
        except Exception as exc:
            raise BrokerAdapterError("CCXT fetch_balance failed.") from exc
        q = bal.get(self.quote_currency, {})
        return {
            "cash": float(q.get("free", 0.0)),
            "equity": float(q.get("total", 0.0)),
            "buying_power": float(q.get("free", 0.0)),
        }

    def get_positions(self) -> list[Position]:
        # Spot CCXT balances do not map 1:1 to leveraged positions; return empty.
        return []

    def submit_order(self, order: OrderRequest) -> OrderResult:
        if self.read_only:
            raise LiveExecutionUnauthorizedError(
                "CCXTBrokerAdapter is in read_only mode; order submission blocked."
            )
        try:
            res = self._client.create_order(
                order.symbol,
                order.order_type.value,
                order.side.value,
                order.quantity,
                order.limit_price,
                {"clientOrderId": order.client_order_id},
            )
        except Exception as exc:
            raise BrokerAdapterError("CCXT create_order failed.") from exc

        return OrderResult(
            order_id=str(res["id"]),
            client_order_id=order.client_order_id,
            symbol=order.symbol,
            status=_CCXT_STATUS_MAP.get(str(res.get("status", "")).lower(), OrderStatus.SUBMITTED),
            filled_quantity=float(res.get("filled") or 0.0),
            average_fill_price=float(res["average"]) if res.get("average") else None,
            timestamp=datetime.now(tz=UTC),
        )

    def get_order_status(self, order_id: str, *, symbol: str | None = None) -> OrderResult:
        try:
            res = self._client.fetch_order(order_id, symbol)
        except Exception as exc:
            raise BrokerAdapterError(
                "CCXT fetch_order failed.", context={"order_id": order_id}
            ) from exc
        return OrderResult(
            order_id=str(res["id"]),
            client_order_id=str(res.get("clientOrderId", "")),
            symbol=str(res.get("symbol", symbol or "")),
            status=_CCXT_STATUS_MAP.get(str(res.get("status", "")).lower(), OrderStatus.PENDING),
            filled_quantity=float(res.get("filled") or 0.0),
            average_fill_price=float(res["average"]) if res.get("average") else None,
            timestamp=datetime.now(tz=UTC),
        )

    def cancel_order(self, order_id: str) -> OrderResult:
        if self.read_only:
            raise LiveExecutionUnauthorizedError(
                "CCXTBrokerAdapter is in read_only mode; cancellation blocked."
            )
        try:
            self._client.cancel_order(order_id)
        except Exception as exc:
            raise BrokerAdapterError(
                "CCXT cancel_order failed.", context={"order_id": order_id}
            ) from exc
        return OrderResult(
            order_id=order_id,
            client_order_id="",
            symbol="",
            status=OrderStatus.CANCELLED,
            filled_quantity=0.0,
            timestamp=datetime.now(tz=UTC),
        )
