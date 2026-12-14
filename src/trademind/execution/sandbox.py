"""Sandbox broker execution coordinator connected to Phase 14.3 approval workflow."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from trademind.core.exceptions import (
    BrokerAdapterError,
    OrderValidationError,
    PaperTradingError,
)
from trademind.core.logging import get_logger
from trademind.core.models import (
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    OrderType,
)
from trademind.execution.approval import (
    ApprovalWorkflowStore,
    ReviewLifecycleState,
    SignalReviewProposal,
)
from trademind.execution.brokers.alpaca import AlpacaBrokerAdapter, validate_alpaca_endpoint
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import PortfolioState
from trademind.intelligence.strategy.schemas import TradeDecision

logger = get_logger("execution.sandbox")


class SandboxOrderRecord(BaseModel):
    """Persisted sandbox order and status-verification audit record."""

    signal_id: str
    order_id: str
    client_order_id: str
    broker: str
    symbol: str
    side: OrderSide
    order_type: OrderType
    requested_quantity: float
    filled_quantity: float = 0.0
    average_fill_price: float | None = None
    status: OrderStatus
    sandbox: bool = True
    submitted_at: datetime
    verified_at: datetime
    message: str = ""


class _SandboxStoreSnapshot(BaseModel):
    orders: dict[str, SandboxOrderRecord] = Field(default_factory=dict)
    audit_log: list[str] = Field(default_factory=list)


class SandboxExecutionCoordinator:
    """Executes explicitly approved proposals in verified sandbox broker environments."""

    def __init__(
        self,
        path: str | Path = "data/sandbox_orders.json",
        *,
        risk_engine: RiskManagementEngine | None = None,
    ) -> None:
        self._path = Path(path)
        self._risk = risk_engine or RiskManagementEngine()
        self._orders: dict[str, SandboxOrderRecord] = {}
        self._audit_log: list[str] = []
        if self._path.is_file() or self._path.with_suffix(f"{self._path.suffix}.bak").is_file():
            self._load()

    def _load(self) -> None:
        bak = self._path.with_suffix(f"{self._path.suffix}.bak")
        last_err: Exception | None = None
        for candidate in (self._path, bak):
            if not candidate.is_file():
                continue
            try:
                snap = _SandboxStoreSnapshot.model_validate_json(
                    candidate.read_text(encoding="utf-8")
                )
                self._orders = snap.orders
                self._audit_log = snap.audit_log
                return
            except (ValidationError, ValueError) as exc:
                last_err = exc
        raise PaperTradingError(
            "Failed to load sandbox orders store.", context={"path": str(self._path)}
        ) from last_err

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        snap = _SandboxStoreSnapshot(orders=self._orders, audit_log=self._audit_log)
        if self._path.exists():
            bak = self._path.with_suffix(f"{self._path.suffix}.bak")
            bak.write_text(self._path.read_text(encoding="utf-8"), encoding="utf-8")
        tmp = self._path.with_suffix(f"{self._path.suffix}.tmp")
        tmp.write_text(snap.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    @staticmethod
    def verify_sandbox_environment(broker: Any) -> dict[str, Any]:
        """Ensure broker adapter is explicitly configured for sandbox/paper, never live."""
        if not getattr(broker, "is_sandbox", False):
            raise BrokerAdapterError(
                "Refusing non-sandbox broker adapter in SandboxExecutionCoordinator."
            )
        if isinstance(broker, AlpacaBrokerAdapter):
            _, verified_sandbox = validate_alpaca_endpoint(broker.base_url, paper=True)
            if not verified_sandbox:
                raise BrokerAdapterError("Alpaca endpoint failed independent sandbox check.")
        acct = broker.connect()
        env = str(acct.get("environment", "")).lower()
        if "sandbox" not in env and "paper" not in env:
            raise BrokerAdapterError(
                "Broker account is not a sandbox/paper environment.",
                context={"environment": env},
            )
        return dict(acct)

    def execute_approved_signal(
        self,
        signal_id: str,
        *,
        approval_store: ApprovalWorkflowStore,
        broker: Any,
        current_price: float,
        market_data_timestamp: datetime | None = None,
        data_is_fresh: bool = True,
        max_data_age_seconds: float = 300.0,
        atr_value: float | None = None,
        order_type: OrderType = OrderType.MARKET,
        now: datetime | None = None,
    ) -> SandboxOrderRecord:
        """Execute steps 1-12 of the sandbox order workflow with unified pre-execution gates."""
        prop = approval_store.get(signal_id)
        if prop is None:
            raise OrderValidationError(
                "Signal proposal not found.", context={"signal_id": signal_id}
            )
        if prop.requested_mode not in ("sandbox", "paper"):
            raise OrderValidationError(
                f"Sandbox coordinator requires sandbox/paper approval (got {prop.requested_mode}).",
                context={"signal_id": signal_id},
            )

        # Verify sandbox environment + retrieve account, balance, positions first
        acct = self.verify_sandbox_environment(broker)
        bal = broker.get_balance()
        positions = broker.get_positions()
        equity = float(bal.get("equity", acct.get("equity", 0.0)))
        buying_power = float(bal.get("buying_power", bal.get("cash", 0.0)))
        open_notional = sum(abs((p.current_price or p.entry_price) * p.quantity) for p in positions)

        prop, _ = approval_store.validate_pre_execution(
            signal_id,
            current_price=current_price,
            market_data_timestamp=market_data_timestamp,
            portfolio=PortfolioState(
                account_equity=equity,
                open_notional_value=open_notional,
                open_symbols=[p.symbol for p in positions],
            ),
            available_buying_power=buying_power,
            data_is_fresh=data_is_fresh,
            max_data_age_seconds=max_data_age_seconds,
            atr_value=atr_value,
            risk_engine=self._risk,
            already_executed=signal_id in self._orders,
            now=now,
        )
        po = prop.proposed_order
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)

        prop = approval_store._transition(
            prop,
            ReviewLifecycleState.EXECUTION_REQUESTED,
            execution_attempts=prop.execution_attempts + 1,
        )
        approval_store.save()

        req = OrderRequest(
            client_order_id=signal_id,
            symbol=po.symbol,
            side=OrderSide.BUY if po.direction == TradeDecision.LONG else OrderSide.SELL,
            order_type=order_type,
            quantity=po.position_size,
            limit_price=po.entry_price if order_type != OrderType.MARKET else None,
            stop_loss=po.stop_loss,
            take_profit=po.take_profit_1,
            signal_id=signal_id,
        )

        try:
            submitted: OrderResult = broker.submit_order(req)
        except BrokerAdapterError as exc:
            # Never blindly retry on ambiguous timeout or broker error
            self._audit_log.append(
                f"{ref_now.isoformat()} | SUBMIT_ERROR | {signal_id} | {exc.message}"
            )
            approval_store._transition(
                prop, ReviewLifecycleState.FAILED, failure_reason=exc.message
            )
            approval_store.save()
            self.save()
            raise

        # Step 10: Retrieve and verify actual order status (never assume success from submit alone)
        verified: OrderResult = broker.get_order_status(submitted.order_id)
        rec = SandboxOrderRecord(
            signal_id=signal_id,
            order_id=verified.order_id,
            client_order_id=signal_id,
            broker=str(acct.get("broker", "sandbox")),
            symbol=po.symbol,
            side=req.side,
            order_type=order_type,
            requested_quantity=po.position_size,
            filled_quantity=verified.filled_quantity,
            average_fill_price=verified.average_fill_price,
            status=verified.status,
            sandbox=True,
            submitted_at=ref_now,
            verified_at=datetime.now(tz=UTC),
            message=verified.message or f"Sandbox status={verified.status.value}",
        )
        self._orders[signal_id] = rec
        self._audit_log.append(
            f"{ref_now.isoformat()} | VERIFIED | {signal_id} | "
            f"order_id={rec.order_id} | status={rec.status.value}"
        )
        self.save()

        if verified.status == OrderStatus.REJECTED:
            approval_store._transition(
                prop,
                ReviewLifecycleState.FAILED,
                failure_reason=f"Sandbox broker rejected order {verified.order_id}.",
            )
            approval_store.save()
            raise BrokerAdapterError(f"Sandbox order {verified.order_id} rejected by broker.")

        approval_store._transition(
            prop,
            ReviewLifecycleState.EXECUTED,
            execution_result=rec.model_dump(mode="json"),
        )
        approval_store.save()
        return rec

    def get_last_order(self) -> SandboxOrderRecord | None:
        if not self._orders:
            return None
        return sorted(self._orders.values(), key=lambda o: o.submitted_at, reverse=True)[0]

    def list_orders(self) -> list[SandboxOrderRecord]:
        return sorted(self._orders.values(), key=lambda o: o.submitted_at, reverse=True)

    def refresh_order_status(self, order_id: str, broker: Any) -> SandboxOrderRecord:
        res: OrderResult = broker.get_order_status(order_id)
        for sid, rec in self._orders.items():
            if rec.order_id == order_id:
                updated = rec.model_copy(
                    update={
                        "status": res.status,
                        "filled_quantity": res.filled_quantity,
                        "average_fill_price": res.average_fill_price,
                        "verified_at": datetime.now(tz=UTC),
                    }
                )
                self._orders[sid] = updated
                self.save()
                return updated
        raise OrderValidationError("Sandbox order not found.", context={"order_id": order_id})

    def cancel_pending_order(self, order_id: str, broker: Any) -> SandboxOrderRecord:
        res: OrderResult = broker.cancel_order(order_id)
        for sid, rec in self._orders.items():
            if rec.order_id == order_id:
                updated = rec.model_copy(
                    update={
                        "status": res.status,
                        "verified_at": datetime.now(tz=UTC),
                        "message": "Cancelled by user.",
                    }
                )
                self._orders[sid] = updated
                self._audit_log.append(
                    f"{datetime.now(tz=UTC).isoformat()} | CANCELLED | {sid} | {order_id}"
                )
                self.save()
                return updated
        raise OrderValidationError("Sandbox order not found.", context={"order_id": order_id})


_ = SignalReviewProposal
