"""Authorization-gated Live Execution wrapper with kill switch and audit logs."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from pydantic import BaseModel

from trademind.core.config import ExecutionSettings
from trademind.core.exceptions import (
    LiveExecutionUnauthorizedError,
    OrderValidationError,
    RiskLimitExceededError,
)
from trademind.core.logging import get_logger
from trademind.core.models import (
    OrderRequest,
    OrderResult,
    OrderSide,
    Position,
    SignalDirection,
    TradeSignal,
)

logger = get_logger("execution.live")


class LiveBrokerClient(Protocol):
    def get_account_balance(self) -> dict[str, float]: ...

    def get_positions(self) -> list[Position]: ...

    def submit_order(self, order: OrderRequest) -> OrderResult: ...

    def get_order_status(self, order_id: str) -> OrderResult: ...


class LiveExecutionPermissions(BaseModel):
    """Explicit permissions and hard order caps required before live routing."""

    explicit_user_authorization: bool = False
    allow_live_orders: bool = False
    require_order_confirmation: bool = True
    max_order_notional_usd: float = 10_000.0
    max_order_quantity: float = 1_000.0
    max_open_positions: int = 5


class AuditLogEntry(BaseModel):
    timestamp: datetime
    action: str
    symbol: str
    client_order_id: str
    authorized: bool
    outcome: str
    details: str = ""


class AuthorizedLiveExecutor:
    """Enforces 10-point safety gate before any order reaches a live broker adapter."""

    def __init__(
        self,
        *,
        broker: LiveBrokerClient,
        settings: ExecutionSettings,
        permissions: LiveExecutionPermissions | None = None,
        confirmation_handler: Callable[[OrderRequest], bool] | None = None,
    ) -> None:
        self._broker = broker
        self._settings = settings
        self.permissions = permissions or LiveExecutionPermissions()
        self._confirm = confirmation_handler
        self._kill_switch_active: bool = False
        self._submitted_client_ids: set[str] = set()
        self.audit_log: list[AuditLogEntry] = []

    def activate_kill_switch(self, reason: str = "Manual kill switch activated") -> None:
        self._kill_switch_active = True
        self.audit_log.append(
            AuditLogEntry(
                timestamp=datetime.now(tz=UTC),
                action="KILL_SWITCH",
                symbol="ALL",
                client_order_id="",
                authorized=False,
                outcome="BLOCKED",
                details=reason,
            )
        )
        logger.critical("LIVE EXECUTION KILL SWITCH ACTIVATED: %s", reason)

    def _record(
        self, action: str, order: OrderRequest, *, authorized: bool, outcome: str, details: str = ""
    ) -> None:
        self.audit_log.append(
            AuditLogEntry(
                timestamp=datetime.now(tz=UTC),
                action=action,
                symbol=order.symbol,
                client_order_id=order.client_order_id,
                authorized=authorized,
                outcome=outcome,
                details=details,
            )
        )

    def submit_order(
        self,
        order: OrderRequest,
        *,
        reference_price: float,
        user_confirmed: bool = False,
    ) -> OrderResult:
        """Validate all live authorization, duplicate, balance, limit, and kill-switch gates."""
        if self._kill_switch_active:
            self._record(
                "SUBMIT_ORDER",
                order,
                authorized=False,
                outcome="REJECTED",
                details="Kill switch active",
            )
            raise LiveExecutionUnauthorizedError(
                "Kill switch is active; all live orders are blocked."
            )

        if (
            self._settings.mode != "live"
            or not self._settings.live_trading_enabled
            or not self.permissions.explicit_user_authorization
            or not self.permissions.allow_live_orders
        ):
            self._record(
                "SUBMIT_ORDER",
                order,
                authorized=False,
                outcome="REJECTED",
                details="Not authorized",
            )
            raise LiveExecutionUnauthorizedError(
                "Live execution requires mode='live', live_trading_enabled=True, "
                "explicit_user_authorization=True, and allow_live_orders=True."
            )

        if order.client_order_id in self._submitted_client_ids:
            self._record(
                "SUBMIT_ORDER",
                order,
                authorized=True,
                outcome="REJECTED",
                details="Duplicate order",
            )
            raise OrderValidationError(
                "Duplicate client_order_id blocked.",
                context={"client_order_id": order.client_order_id},
            )

        if order.stop_loss is None:
            self._record(
                "SUBMIT_ORDER",
                order,
                authorized=True,
                outcome="REJECTED",
                details="Missing stop_loss",
            )
            raise OrderValidationError("Live orders require an explicit stop_loss.")

        est_notional = order.quantity * reference_price
        if order.quantity > self.permissions.max_order_quantity:
            raise RiskLimitExceededError(
                "Order quantity exceeds max_order_quantity.",
                context={"qty": order.quantity, "max": self.permissions.max_order_quantity},
            )
        if est_notional > self.permissions.max_order_notional_usd:
            raise RiskLimitExceededError(
                "Order notional exceeds max_order_notional_usd.",
                context={"notional": est_notional, "max": self.permissions.max_order_notional_usd},
            )

        # Balance & position validation
        bal = self._broker.get_account_balance()
        if order.side == OrderSide.BUY and bal.get("buying_power", 0.0) < est_notional:
            raise RiskLimitExceededError(
                "Insufficient buying power for live order.",
                context={"required": est_notional, "buying_power": bal.get("buying_power", 0.0)},
            )
        positions = self._broker.get_positions()
        if len(positions) >= self.permissions.max_open_positions:
            raise RiskLimitExceededError("Maximum live open positions reached.")

        # Explicit confirmation gate
        if self.permissions.require_order_confirmation:
            confirmed = user_confirmed or (self._confirm(order) if self._confirm else False)
            if not confirmed:
                self._record(
                    "SUBMIT_ORDER",
                    order,
                    authorized=True,
                    outcome="REJECTED",
                    details="Unconfirmed",
                )
                raise LiveExecutionUnauthorizedError("Explicit user order confirmation required.")

        self._submitted_client_ids.add(order.client_order_id)
        result = self._broker.submit_order(order)
        verified = self._broker.get_order_status(result.order_id)
        self._record(
            "SUBMIT_ORDER",
            order,
            authorized=True,
            outcome=verified.status.value,
            details=f"order_id={verified.order_id}",
        )
        return verified

    def execute_signal(self, signal: TradeSignal, quantity: float) -> OrderResult:
        """ExecutionEngine Protocol adapter (still requires confirmation_handler)."""
        if signal.direction == SignalDirection.NEUTRAL:
            raise OrderValidationError("Cannot execute NEUTRAL signal.")
        order = OrderRequest(
            client_order_id=signal.signal_id,
            symbol=signal.symbol,
            side=OrderSide.BUY if signal.direction == SignalDirection.LONG else OrderSide.SELL,
            quantity=quantity,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            signal_id=signal.signal_id,
        )
        return self.submit_order(order, reference_price=signal.entry_price, user_confirmed=False)

    def close_position(self, symbol: str) -> OrderResult:
        raise LiveExecutionUnauthorizedError(
            "Use explicit confirmed order submission to close live positions.",
            context={"symbol": symbol},
        )
