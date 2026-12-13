"""Authorization-gated Live Execution wrapper with kill switch and audit logs."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from pydantic import BaseModel, Field

from trademind.core.config import ExecutionSettings
from trademind.core.exceptions import (
    BrokerAdapterError,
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


class BrokerCapabilities(BaseModel):
    """Explicit broker/exchange capabilities (safe conservative defaults)."""

    supports_short_selling: bool = False
    supports_margin: bool = False
    short_margin_requirement: float = Field(default=1.0, gt=0.0, le=2.0)
    max_leverage: float = Field(default=1.0, ge=1.0, le=50.0)


class LiveExecutionPermissions(BaseModel):
    """Explicit permissions and hard order caps required before live routing."""

    explicit_user_authorization: bool = False
    allow_live_orders: bool = False
    allow_short_selling: bool = False
    require_order_confirmation: bool = True
    max_order_notional_usd: float = Field(default=10_000.0, gt=0.0)
    max_order_quantity: float = Field(default=1_000.0, gt=0.0)
    max_position_exposure_usd: float = Field(default=25_000.0, gt=0.0)
    max_open_positions: int = Field(default=5, ge=1)


class AuditLogEntry(BaseModel):
    timestamp: datetime
    action: str
    symbol: str
    client_order_id: str
    authorized: bool
    outcome: str
    details: str = ""


class AuthorizedLiveExecutor:
    """Enforces authorization, SELL/short collateral, exposure, and kill-switch gates."""

    def __init__(
        self,
        *,
        broker: LiveBrokerClient,
        settings: ExecutionSettings,
        permissions: LiveExecutionPermissions | None = None,
        capabilities: BrokerCapabilities | None = None,
        confirmation_handler: Callable[[OrderRequest], bool] | None = None,
    ) -> None:
        self._broker = broker
        self._settings = settings
        self.permissions = permissions or LiveExecutionPermissions()
        broker_caps = getattr(broker, "capabilities", None)
        self.capabilities = capabilities or (
            broker_caps if isinstance(broker_caps, BrokerCapabilities) else BrokerCapabilities()
        )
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

    def _validate_account_and_exposure(
        self,
        order: OrderRequest,
        *,
        reference_price: float,
    ) -> None:
        bal = self._broker.get_account_balance()
        if not isinstance(bal, dict) or "buying_power" not in bal or "equity" not in bal:
            raise BrokerAdapterError(
                "Broker account balance missing required fields ('equity', 'buying_power')."
            )
        equity = float(bal["equity"])
        buying_power = float(bal["buying_power"])
        if equity <= 0:
            raise RiskLimitExceededError("Account equity must be positive for live trading.")

        positions = self._broker.get_positions()
        existing_long_qty = sum(
            p.quantity for p in positions if p.symbol == order.symbol and p.side == OrderSide.BUY
        )
        existing_short_qty = sum(
            p.quantity for p in positions if p.symbol == order.symbol and p.side == OrderSide.SELL
        )
        has_symbol_pos = existing_long_qty > 0 or existing_short_qty > 0

        if order.side == OrderSide.BUY:
            closing_short_qty = min(order.quantity, existing_short_qty)
            new_long_qty = max(0.0, order.quantity - closing_short_qty)
            if new_long_qty > 0:
                if not has_symbol_pos and len(positions) >= self.permissions.max_open_positions:
                    raise RiskLimitExceededError("Maximum live open positions reached.")
                required_bp = new_long_qty * reference_price
                if buying_power < required_bp:
                    raise RiskLimitExceededError(
                        "Insufficient buying power for live BUY order.",
                        context={"required": required_bp, "buying_power": buying_power},
                    )
                post_exposure = (existing_long_qty + new_long_qty) * reference_price
                if post_exposure > self.permissions.max_position_exposure_usd:
                    raise RiskLimitExceededError(
                        "Post-trade symbol exposure exceeds max_position_exposure_usd.",
                        context={
                            "post_exposure": post_exposure,
                            "max": self.permissions.max_position_exposure_usd,
                        },
                    )
        else:
            # SELL: distinguish selling existing long vs opening/increasing short
            closing_long_qty = min(order.quantity, existing_long_qty)
            new_short_qty = max(0.0, order.quantity - closing_long_qty)
            if new_short_qty > 0:
                if not self.capabilities.supports_short_selling:
                    raise LiveExecutionUnauthorizedError(
                        "Broker/adapter does not support short selling for SELL order.",
                        context={"symbol": order.symbol, "short_qty": new_short_qty},
                    )
                if not self.permissions.allow_short_selling:
                    raise LiveExecutionUnauthorizedError(
                        "Short selling is disabled in LiveExecutionPermissions.",
                        context={"symbol": order.symbol, "short_qty": new_short_qty},
                    )
                if not has_symbol_pos and len(positions) >= self.permissions.max_open_positions:
                    raise RiskLimitExceededError("Maximum live open positions reached.")

                required_margin = (
                    new_short_qty * reference_price * self.capabilities.short_margin_requirement
                )
                if buying_power < required_margin or equity < required_margin:
                    raise RiskLimitExceededError(
                        "Insufficient margin/collateral for short SELL order.",
                        context={
                            "required_margin": required_margin,
                            "buying_power": buying_power,
                            "equity": equity,
                        },
                    )
                post_short_exposure = (existing_short_qty + new_short_qty) * reference_price
                if post_short_exposure > self.permissions.max_position_exposure_usd:
                    raise RiskLimitExceededError(
                        "Post-trade short exposure exceeds max_position_exposure_usd.",
                        context={
                            "post_exposure": post_short_exposure,
                            "max": self.permissions.max_position_exposure_usd,
                        },
                    )

    def submit_order(
        self,
        order: OrderRequest,
        *,
        reference_price: float,
        user_confirmed: bool = False,
    ) -> OrderResult:
        """Validate authorization, duplicate, balance, SELL/short, and kill-switch gates."""
        if reference_price <= 0:
            raise OrderValidationError("reference_price must be positive.")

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

        self._validate_account_and_exposure(order, reference_price=reference_price)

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
        try:
            result = self._broker.submit_order(order)
            verified = self._broker.get_order_status(result.order_id)
        except Exception as exc:
            self._record(
                "SUBMIT_ORDER",
                order,
                authorized=True,
                outcome="UNCERTAIN",
                details=f"Broker submission/verification failed: {exc}",
            )
            raise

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
