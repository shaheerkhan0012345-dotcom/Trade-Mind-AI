"""Phase 17.1 unified sandbox broker protocol and capability error types."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from trademind.core.exceptions import BrokerAdapterError
from trademind.core.models import OrderRequest, OrderResult, Position


class BrokerUnsupportedOperationError(BrokerAdapterError):
    """Raised when a broker/exchange sandbox does not support the requested operation."""


@runtime_checkable
class SandboxBrokerProtocol(Protocol):
    """Unified interface for broker and exchange sandbox adapters."""

    is_sandbox: bool
    read_only: bool

    def connect(self) -> dict[str, Any]: ...

    def disconnect(self) -> None: ...

    def validate_auth(self) -> bool: ...

    def get_account(self) -> dict[str, Any]: ...

    def get_balance(self) -> dict[str, float]: ...

    def get_positions(self) -> list[Position]: ...

    def get_market_info(self, symbol: str) -> dict[str, Any]: ...

    def submit_order(self, order: OrderRequest) -> OrderResult: ...

    def get_order_status(self, order_id: str, *, symbol: str | None = None) -> OrderResult: ...

    def cancel_order(self, order_id: str, *, symbol: str | None = None) -> OrderResult: ...

    def get_open_orders(self, *, symbol: str | None = None) -> list[OrderResult]: ...

    def get_order_history(
        self, *, symbol: str | None = None, limit: int = 50
    ) -> list[OrderResult]: ...

    def get_fills(self, *, symbol: str | None = None, limit: int = 50) -> list[dict[str, Any]]: ...
