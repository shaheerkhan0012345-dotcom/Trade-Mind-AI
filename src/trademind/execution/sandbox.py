"""Sandbox broker execution coordinator connected to Phase 14.3 approval workflow."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from trademind.core.config import Settings, get_settings
from trademind.core.exceptions import (
    BrokerAdapterError,
    LiveExecutionUnauthorizedError,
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
from trademind.execution.brokers.base import BrokerUnsupportedOperationError
from trademind.execution.brokers.binance_testnet import (
    BinanceSpotTestnetAdapter,
    validate_binance_testnet_endpoint,
)
from trademind.execution.brokers.ccxt_adapter import CCXTBrokerAdapter
from trademind.execution.brokers.registry import get_sandbox_capability
from trademind.execution.proposal_presenter import get_market_contract_spec
from trademind.execution.reliability import (
    PortfolioExposureReport,
    ProviderCircuitBreaker,
    SandboxExecutionAuditEntry,
    compute_portfolio_exposure,
)
from trademind.intelligence.market_data.markets import detect_market_session
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import PortfolioState
from trademind.intelligence.strategy.schemas import TradeDecision

logger = get_logger("execution.sandbox")

_TERMINAL_ORDER_STATUSES = frozenset(
    {
        OrderStatus.FILLED,
        OrderStatus.CANCELLED,
        OrderStatus.REJECTED,
        OrderStatus.EXPIRED,
        OrderStatus.FAILED,
    }
)


class FillRecord(BaseModel):
    """Normalized individual execution fill record."""

    fill_id: str
    quantity: float
    price: float
    fee: float = 0.0
    fee_currency: str = "USD"
    timestamp: datetime


class PositionReconciliationReport(BaseModel):
    """Comparison of internal position records against actual sandbox account positions."""

    checked_at: datetime
    matched: list[str] = Field(default_factory=list)
    new_external_positions: list[str] = Field(default_factory=list)
    missing_on_broker: list[str] = Field(default_factory=list)
    quantity_mismatches: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    in_sync: bool = True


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
    remaining_quantity: float = 0.0
    average_fill_price: float | None = None
    status: OrderStatus
    sandbox: bool = True
    submitted_at: datetime
    verified_at: datetime
    provider_updated_at: datetime | None = None
    status_history: list[dict[str, Any]] = Field(default_factory=list)
    fills: list[FillRecord] = Field(default_factory=list)
    estimated_fees: float = 0.0
    actual_fees: float = 0.0
    estimated_slippage: float = 0.0
    actual_slippage: float | None = None
    realized_pnl: float | None = None
    message: str = ""


class _SandboxStoreSnapshot(BaseModel):
    orders: dict[str, SandboxOrderRecord] = Field(default_factory=dict)
    audit_log: list[str] = Field(default_factory=list)
    execution_audits: list[SandboxExecutionAuditEntry] = Field(default_factory=list)


class SandboxExecutionCoordinator:
    """Executes explicitly approved proposals in verified sandbox broker environments."""

    def __init__(
        self,
        path: str | Path = "data/sandbox_orders.json",
        *,
        risk_engine: RiskManagementEngine | None = None,
        circuit_breaker: ProviderCircuitBreaker | None = None,
    ) -> None:
        self._path = Path(path)
        self._risk = risk_engine or RiskManagementEngine()
        self._circuit_breaker = circuit_breaker or ProviderCircuitBreaker(failure_threshold=3)
        self._orders: dict[str, SandboxOrderRecord] = {}
        self._audit_log: list[str] = []
        self._execution_audits: list[SandboxExecutionAuditEntry] = []
        if self._path.is_file() or self._path.with_suffix(f"{self._path.suffix}.bak").is_file():
            self._load()

    @property
    def circuit_breaker(self) -> ProviderCircuitBreaker:
        return self._circuit_breaker

    def list_execution_audits(
        self, signal_id: str | None = None
    ) -> list[SandboxExecutionAuditEntry]:
        if signal_id:
            return [a for a in self._execution_audits if a.signal_id == signal_id]
        return list(self._execution_audits)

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
                self._execution_audits = snap.execution_audits
                return
            except (ValidationError, ValueError) as exc:
                last_err = exc
        raise PaperTradingError(
            "Failed to load sandbox orders store.", context={"path": str(self._path)}
        ) from last_err

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        snap = _SandboxStoreSnapshot(
            orders=self._orders,
            audit_log=self._audit_log,
            execution_audits=self._execution_audits,
        )
        if self._path.exists():
            bak = self._path.with_suffix(f"{self._path.suffix}.bak")
            bak.write_text(self._path.read_text(encoding="utf-8"), encoding="utf-8")
        tmp = self._path.with_suffix(f"{self._path.suffix}.tmp")
        tmp.write_text(snap.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def get_order(self, signal_id: str) -> SandboxOrderRecord | None:
        """Retrieve persisted sandbox order record by signal_id."""
        return self._orders.get(signal_id)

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
        elif isinstance(broker, BinanceSpotTestnetAdapter):
            validate_binance_testnet_endpoint(broker.base_url)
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
        min_notional: float = 10.0,
        require_market_open: bool = False,
        settings: Settings | None = None,
        now: datetime | None = None,
    ) -> SandboxOrderRecord:
        """Execute steps 1-12 of the sandbox order workflow with unified pre-execution gates."""
        cfg = settings or get_settings()
        if cfg.execution.mode != "paper" or cfg.execution.live_trading_enabled:
            raise LiveExecutionUnauthorizedError(
                "Sandbox coordinator requires TRADEMIND_EXECUTION__MODE=paper "
                "and TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false."
            )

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

        # Provider capability, market, order-type, and contract-precision validation
        prov_key = (
            "binance_spot_testnet"
            if isinstance(broker, BinanceSpotTestnetAdapter)
            else (
                "ccxt_sandbox"
                if isinstance(broker, CCXTBrokerAdapter)
                else ("alpaca_paper" if isinstance(broker, AlpacaBrokerAdapter) else None)
            )
        )
        po_pre = prop.proposed_order
        if prov_key is not None:
            cap = get_sandbox_capability(prov_key)
            if po_pre.market not in cap.supported_markets:
                raise OrderValidationError(
                    f"Provider '{prov_key}' does not support market '{po_pre.market.value}'.",
                    context={"signal_id": signal_id, "provider": prov_key},
                )
            if order_type not in cap.supported_order_types:
                raise OrderValidationError(
                    f"Provider '{prov_key}' does not support order type '{order_type.value}'.",
                    context={"signal_id": signal_id, "provider": prov_key},
                )

        spec = get_market_contract_spec(po_pre.symbol, po_pre.market)
        if spec.unsupported_reason:
            raise OrderValidationError(
                spec.unsupported_reason,
                context={"signal_id": signal_id, "symbol": po_pre.symbol},
            )
        if po_pre.position_size < spec.min_order_size:
            raise OrderValidationError(
                f"Order quantity ({po_pre.position_size}) is below minimum "
                f"({spec.min_order_size} {spec.unit}).",
                context={"signal_id": signal_id},
            )
        est_notional = po_pre.position_size * spec.contract_multiplier * current_price
        if est_notional < min_notional:
            raise OrderValidationError(
                f"Order notional ({est_notional:.2f}) is below minimum ({min_notional:.2f}).",
                context={"signal_id": signal_id},
            )

        # Idempotency check before contacting broker
        if signal_id in self._orders:
            raise OrderValidationError(
                "Duplicate execution prevented: signal_id already recorded in sandbox orders.",
                context={"signal_id": signal_id},
            )

        # Circuit breaker & optional market-open protection
        cb_key = prov_key or type(broker).__name__.lower()
        self._circuit_breaker.ensure_closed(cb_key)
        if require_market_open:
            ref_chk = now.astimezone(UTC) if now else datetime.now(tz=UTC)
            session = detect_market_session(po_pre.market, ref_chk)
            if session in ("weekend_closed", "after_hours_or_closed"):
                raise OrderValidationError(
                    f"Market {po_pre.market.value} is currently closed ({session}).",
                    context={"signal_id": signal_id, "session": session},
                )

        # Verify sandbox environment + retrieve account, balance, positions first
        acct = self.verify_sandbox_environment(broker)
        if (
            acct.get("trading_blocked")
            or acct.get("account_blocked")
            or acct.get("canTrade") is False
        ):
            raise BrokerAdapterError(
                "Sandbox account has trading restrictions enabled.",
                context={"signal_id": signal_id, "provider": cb_key},
            )
        bal = broker.get_balance()
        positions = broker.get_positions()
        spot_fallback = float(
            bal.get("USDT") or bal.get("USD") or sum(float(v) for v in bal.values())
        )
        equity = float(bal.get("equity", acct.get("equity", spot_fallback)))
        buying_power = float(bal.get("buying_power", bal.get("cash", spot_fallback)))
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
            user_action="EXECUTION_REQUEST",
            execution_request_id=f"SBX-{signal_id}",
            execution_attempts=prop.execution_attempts + 1,
        )
        approval_store.save()

        # Persist internal pending record BEFORE submit_order so timeout never causes blind retry
        self._orders[signal_id] = SandboxOrderRecord(
            signal_id=signal_id,
            order_id=f"PENDING-{signal_id}",
            client_order_id=signal_id,
            broker=str(acct.get("broker", type(broker).__name__)),
            symbol=po.symbol,
            side=OrderSide.BUY if po.direction == TradeDecision.LONG else OrderSide.SELL,
            order_type=order_type,
            requested_quantity=po.position_size,
            status=OrderStatus.PENDING,
            sandbox=True,
            submitted_at=ref_now,
            verified_at=ref_now,
            message="Submitting to sandbox broker...",
        )
        self.save()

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
            # Ambiguous outcome: attempt read-only open-orders check before recording final failure
            self._circuit_breaker.record_failure(cb_key, exc.message, now=ref_now)
            reconciled_match: OrderResult | None = None
            if hasattr(broker, "get_open_orders"):
                try:
                    for oo in broker.get_open_orders(symbol=po.symbol):
                        if oo.client_order_id == signal_id:
                            reconciled_match = oo
                            break
                except Exception:
                    reconciled_match = None

            if reconciled_match is None:
                self._orders[signal_id] = self._orders[signal_id].model_copy(
                    update={
                        "status": OrderStatus.FAILED
                        if hasattr(OrderStatus, "FAILED")
                        else OrderStatus.REJECTED,
                        "message": exc.message,
                    }
                )
                self._audit_log.append(
                    f"{ref_now.isoformat()} | SUBMIT_ERROR | {signal_id} | {exc.message}"
                )
                self._execution_audits.append(
                    SandboxExecutionAuditEntry(
                        timestamp=ref_now,
                        signal_id=signal_id,
                        proposal_id=prop.proposal_id or f"PROP-{signal_id}",
                        proposal_version=prop.proposal_version,
                        execution_id=f"SBX-{signal_id}",
                        provider=cb_key,
                        account_environment=str(acct.get("environment", "sandbox")),
                        risk_validation_result="APPROVED",
                        order_request_summary={
                            "symbol": po.symbol,
                            "side": req.side.value,
                            "type": order_type.value,
                            "quantity": po.position_size,
                        },
                        provider_response_summary={"error": exc.message},
                        final_order_status=OrderStatus.FAILED.value,
                    )
                )
                approval_store._transition(
                    prop,
                    ReviewLifecycleState.FAILED,
                    user_action="EXECUTE_FAILED",
                    execution_request_id=f"SBX-{signal_id}",
                    failure_reason=exc.message,
                )
                approval_store.save()
                self.save()
                raise
            submitted = reconciled_match

        self._circuit_breaker.record_success(cb_key, now=ref_now)

        # Step 10: Retrieve and verify actual order status (never assume success from submit alone)
        if isinstance(broker, (BinanceSpotTestnetAdapter, CCXTBrokerAdapter)):
            verified = broker.get_order_status(submitted.order_id, symbol=po.symbol)
        else:
            verified = broker.get_order_status(submitted.order_id)

        norm_status = verified.status
        if 0 < verified.filled_quantity < po.position_size - 1e-9:
            norm_status = OrderStatus.PARTIALLY_FILLED
        rem_qty = max(0.0, round(po.position_size - verified.filled_quantity, 8))
        now_utc = datetime.now(tz=UTC)
        actual_slip = (
            round(abs(verified.average_fill_price - po.entry_price) * verified.filled_quantity, 4)
            if verified.average_fill_price is not None and verified.filled_quantity > 0
            else None
        )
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
            remaining_quantity=rem_qty,
            average_fill_price=verified.average_fill_price,
            status=norm_status,
            sandbox=True,
            submitted_at=ref_now,
            verified_at=now_utc,
            provider_updated_at=verified.timestamp,
            status_history=[
                {
                    "status": norm_status.value,
                    "filled_quantity": verified.filled_quantity,
                    "timestamp": now_utc.isoformat(),
                    "note": verified.message or "Verified after submit",
                }
            ],
            estimated_fees=prop.estimated_fees,
            estimated_slippage=prop.estimated_slippage,
            actual_slippage=actual_slip,
            message=verified.message or f"Sandbox status={norm_status.value}",
        )
        self._orders[signal_id] = rec
        self._audit_log.append(
            f"{ref_now.isoformat()} | VERIFIED | {signal_id} | "
            f"order_id={rec.order_id} | status={rec.status.value}"
        )
        self._execution_audits.append(
            SandboxExecutionAuditEntry(
                timestamp=now_utc,
                signal_id=signal_id,
                proposal_id=prop.proposal_id or f"PROP-{signal_id}",
                proposal_version=prop.proposal_version,
                execution_id=f"SBX-{signal_id}",
                provider=cb_key,
                account_environment=str(acct.get("environment", "sandbox")),
                risk_validation_result="APPROVED",
                order_request_summary={
                    "symbol": po.symbol,
                    "side": req.side.value,
                    "type": order_type.value,
                    "quantity": po.position_size,
                },
                provider_response_summary={
                    "order_id": rec.order_id,
                    "filled_quantity": rec.filled_quantity,
                    "average_fill_price": rec.average_fill_price,
                },
                final_order_status=rec.status.value,
            )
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

    def sync_order_status(
        self,
        signal_id: str,
        *,
        broker: Any,
        now: datetime | None = None,
    ) -> SandboxOrderRecord:
        """Synchronize latest provider status & fills without regressing newer state."""
        rec = self._orders.get(signal_id)
        if rec is None:
            raise OrderValidationError("Sandbox order not found.", context={"signal_id": signal_id})

        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        if isinstance(broker, (BinanceSpotTestnetAdapter, CCXTBrokerAdapter)):
            latest: OrderResult = broker.get_order_status(rec.order_id, symbol=rec.symbol)
        else:
            latest = broker.get_order_status(rec.order_id)

        # Guard against stale/older responses overwriting newer state
        if rec.provider_updated_at and latest.timestamp < rec.provider_updated_at:
            self._audit_log.append(
                f"{ref_now.isoformat()} | STALE_STATUS_IGNORED | {signal_id} | "
                f"latest={latest.timestamp.isoformat()} < "
                f"recorded={rec.provider_updated_at.isoformat()}"
            )
            self.save()
            return rec
        if rec.status in _TERMINAL_ORDER_STATUSES and latest.status not in _TERMINAL_ORDER_STATUSES:
            self._audit_log.append(
                f"{ref_now.isoformat()} | UNEXPECTED_REGRESSION_IGNORED | {signal_id} | "
                f"{rec.status.value} -> {latest.status.value}"
            )
            self.save()
            return rec

        filled_qty = max(rec.filled_quantity, latest.filled_quantity)
        norm_status = latest.status
        if 0 < filled_qty < rec.requested_quantity - 1e-9:
            norm_status = OrderStatus.PARTIALLY_FILLED
        rem_qty = max(0.0, round(rec.requested_quantity - filled_qty, 8))

        fills = list(rec.fills)
        actual_fees = rec.actual_fees
        if hasattr(broker, "get_fills"):
            try:
                raw_fills = broker.get_fills(symbol=rec.symbol, limit=50)
                seen_ids = {f.fill_id for f in fills}
                for rf in raw_fills:
                    fid = str(rf.get("id") or rf.get("trade_id") or "")
                    if not fid or fid in seen_ids:
                        continue
                    seen_ids.add(fid)
                    fee_val = float(rf.get("commission", rf.get("fee", 0.0)) or 0.0)
                    fills.append(
                        FillRecord(
                            fill_id=fid,
                            quantity=float(rf.get("qty", rf.get("quantity", 0.0)) or 0.0),
                            price=float(rf.get("price", 0.0) or 0.0),
                            fee=fee_val,
                            fee_currency=str(rf.get("commissionAsset", "USD")),
                            timestamp=ref_now,
                        )
                    )
                    actual_fees = round(actual_fees + fee_val, 6)
            except (BrokerUnsupportedOperationError, BrokerAdapterError):
                pass

        history = list(rec.status_history)
        if norm_status.value != rec.status.value or filled_qty != rec.filled_quantity:
            history.append(
                {
                    "status": norm_status.value,
                    "filled_quantity": filled_qty,
                    "timestamp": ref_now.isoformat(),
                    "note": latest.message or "Synced from provider",
                }
            )

        updated = rec.model_copy(
            update={
                "status": norm_status,
                "filled_quantity": filled_qty,
                "remaining_quantity": rem_qty,
                "average_fill_price": latest.average_fill_price or rec.average_fill_price,
                "verified_at": ref_now,
                "provider_updated_at": latest.timestamp,
                "status_history": history,
                "fills": fills,
                "actual_fees": actual_fees,
            }
        )
        self._orders[signal_id] = updated
        self.save()
        return updated

    def cancel_sandbox_order(
        self,
        signal_id: str,
        *,
        broker: Any,
        now: datetime | None = None,
    ) -> SandboxOrderRecord:
        """Retrieve current status, request cancellation, and re-query to verify final status."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        current = self.sync_order_status(signal_id, broker=broker, now=ref_now)
        if current.status in _TERMINAL_ORDER_STATUSES:
            raise OrderValidationError(
                f"Order {current.order_id} is already terminal ({current.status.value}).",
                context={"signal_id": signal_id},
            )

        hist = list(current.status_history)
        hist.append(
            {
                "status": OrderStatus.CANCEL_REQUESTED.value,
                "filled_quantity": current.filled_quantity,
                "timestamp": ref_now.isoformat(),
                "note": "Cancellation requested",
            }
        )
        self._orders[signal_id] = current.model_copy(
            update={"status": OrderStatus.CANCEL_REQUESTED, "status_history": hist}
        )
        self.save()

        if isinstance(broker, (BinanceSpotTestnetAdapter, CCXTBrokerAdapter)):
            broker.cancel_order(current.order_id, symbol=current.symbol)
        else:
            broker.cancel_order(current.order_id)

        # Re-query provider to verify actual final status
        return self.sync_order_status(signal_id, broker=broker, now=ref_now)

    def get_portfolio_exposure(
        self,
        *,
        broker: Any,
        provider: str,
        now: datetime | None = None,
    ) -> PortfolioExposureReport:
        """Compute normalized exposure breakdown across broker positions and open orders."""
        bal = broker.get_balance()
        acct = broker.get_account()
        spot_fallback = float(
            bal.get("USDT") or bal.get("USD") or sum(float(v) for v in bal.values())
        )
        equity = float(bal.get("equity", acct.get("equity", spot_fallback)))
        positions = broker.get_positions()
        open_orders = None
        unavail_reason: str | None = None
        if hasattr(broker, "get_open_orders"):
            try:
                open_orders = broker.get_open_orders()
            except BrokerUnsupportedOperationError as exc:
                unavail_reason = str(exc)
        else:
            unavail_reason = f"Provider '{provider}' does not expose get_open_orders."
        return compute_portfolio_exposure(
            account_equity=equity,
            provider=provider,
            positions=positions,
            open_orders=open_orders,
            open_orders_unavailable_reason=unavail_reason,
            asset_class_by_symbol={
                rec.symbol: ("crypto" if rec.symbol.endswith("USDT") else "equity")
                for rec in self._orders.values()
            },
            now=now,
        )

    def reconcile_positions(
        self,
        *,
        broker: Any,
        internal_positions: dict[str, tuple[str, float]] | None = None,
        now: datetime | None = None,
    ) -> PositionReconciliationReport:
        """Compare internal position records with actual sandbox account positions."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        broker_positions = {p.symbol: p for p in broker.get_positions()}

        expected: dict[str, tuple[str, float]] = {}
        if internal_positions is not None:
            expected = dict(internal_positions)
        else:
            for rec in self._orders.values():
                if rec.filled_quantity > 0 and rec.status in (
                    OrderStatus.FILLED,
                    OrderStatus.PARTIALLY_FILLED,
                ):
                    side_lbl = "long" if rec.side == OrderSide.BUY else "short"
                    prev_side, prev_qty = expected.get(rec.symbol, (side_lbl, 0.0))
                    expected[rec.symbol] = (prev_side, round(prev_qty + rec.filled_quantity, 8))

        matched: list[str] = []
        new_ext: list[str] = []
        missing_brk: list[str] = []
        mismatches: list[dict[str, Any]] = []
        warnings: list[str] = []

        all_syms = sorted(set(expected.keys()) | set(broker_positions.keys()))
        for sym in all_syms:
            exp = expected.get(sym)
            brk = broker_positions.get(sym)
            if exp is None and brk is not None:
                new_ext.append(sym)
                warnings.append(
                    f"External position detected on broker for {sym} (qty={brk.quantity})."
                )
            elif exp is not None and brk is None:
                missing_brk.append(sym)
                warnings.append(
                    f"Internal position for {sym} (qty={exp[1]}) is absent on broker "
                    "(closed externally?)."
                )
            elif exp is not None and brk is not None:
                exp_norm = "long" if exp[0].lower() in ("long", "buy") else "short"
                brk_norm = "long" if brk.side.value.lower() in ("long", "buy") else "short"
                if abs(exp[1] - brk.quantity) > 1e-6 or exp_norm != brk_norm:
                    mismatches.append(
                        {
                            "symbol": sym,
                            "internal_side": exp[0],
                            "internal_quantity": exp[1],
                            "broker_side": brk.side.value,
                            "broker_quantity": brk.quantity,
                        }
                    )
                    warnings.append(
                        f"Position mismatch for {sym}: internal={exp[1]} vs broker={brk.quantity}."
                    )
                else:
                    matched.append(sym)

        return PositionReconciliationReport(
            checked_at=ref_now,
            matched=matched,
            new_external_positions=new_ext,
            missing_on_broker=missing_brk,
            quantity_mismatches=mismatches,
            warnings=warnings,
            in_sync=not (new_ext or missing_brk or mismatches),
        )

    def refresh_order_status(self, order_id: str, broker: Any) -> SandboxOrderRecord:
        for sid, rec in self._orders.items():
            if rec.order_id == order_id:
                return self.sync_order_status(sid, broker=broker)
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
        raise OrderValidationError("Sandbox order not found.", context={"order_id": order_id})


_ = SignalReviewProposal
