"""Simulated Paper Trading Engine with limit/stop orders, partial fills, and persistence."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from trademind.core.exceptions import PaperTradingError
from trademind.core.models import (
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    SignalDirection,
    TradeSignal,
)


class PaperPendingOrder(BaseModel):
    """Pending simulated LIMIT or STOP order."""

    order_id: str
    client_order_id: str
    simulated: bool = True
    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: float
    limit_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    signal_id: str | None = None
    created_at: datetime
    expires_at: datetime | None = None


class PaperOrderRecord(BaseModel):
    """Full audit record for every simulated order."""

    order_id: str
    signal_id: str | None = None
    simulated: bool = True
    symbol: str
    side: OrderSide
    order_type: OrderType
    requested_quantity: float
    executed_quantity: float = 0.0
    requested_price: float | None = None
    fill_price: float | None = None
    status: OrderStatus
    created_at: datetime
    executed_at: datetime | None = None
    fees: float = 0.0
    slippage: float = 0.0
    rejection_reason: str | None = None


class PaperTradeRecord(BaseModel):
    """Completed or open simulated trade record (explicitly marked simulated)."""

    trade_id: str
    simulated: bool = True
    symbol: str
    side: OrderSide
    quantity: float
    entry_price: float
    exit_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    fees_paid: float = 0.0
    realized_pnl: float = 0.0
    status: str = "open"  # "open" | "closed"
    opened_at: datetime
    closed_at: datetime | None = None
    holding_duration_seconds: float | None = None
    close_reason: str | None = None


class PaperPortfolioReport(BaseModel):
    """Portfolio summary for simulated paper trading."""

    simulated: bool = True
    initial_balance: float
    cash_balance: float
    available_cash: float = 0.0
    reserved_capital: float = 0.0
    used_margin: float = 0.0
    total_equity: float
    realized_pnl: float
    unrealized_pnl: float
    total_fees_paid: float = 0.0
    exposure_value: float = 0.0
    peak_equity: float = 0.0
    max_drawdown_pct: float = 0.0
    open_positions_count: int
    pending_orders_count: int = 0
    closed_trades_count: int
    open_positions: list[Position] = Field(default_factory=list)
    trade_history: list[PaperTradeRecord] = Field(default_factory=list)
    order_history: list[PaperOrderRecord] = Field(default_factory=list)


class _PaperStateSnapshot(BaseModel):
    initial_balance: float
    cash_balance: float
    fee_bps: float
    maker_fee_bps: float | None = None
    slippage_bps: float
    peak_equity: float
    max_drawdown_pct: float
    executed_signal_ids: list[str]
    positions: dict[str, Position]
    open_records: dict[str, PaperTradeRecord]
    closed_records: list[PaperTradeRecord]
    pending_orders: dict[str, PaperPendingOrder]
    orders: list[PaperOrderRecord] = Field(default_factory=list)


class PaperTradingEngine:
    """Simulated execution engine implementing ExecutionEngine protocol with persistence."""

    def __init__(
        self,
        *,
        initial_balance: float = 100_000.0,
        fee_bps_per_side: float = 5.0,
        maker_fee_bps_per_side: float | None = None,
        slippage_bps_per_side: float = 3.0,
        allow_short: bool = True,
        max_open_positions: int = 10,
    ) -> None:
        if initial_balance <= 0:
            raise PaperTradingError("initial_balance must be positive.")
        if fee_bps_per_side < 0 or slippage_bps_per_side < 0:
            raise PaperTradingError("Fee and slippage basis points must be non-negative.")
        self.initial_balance = initial_balance
        self.cash_balance = initial_balance
        self.fee_bps = fee_bps_per_side
        self.maker_fee_bps = (
            maker_fee_bps_per_side if maker_fee_bps_per_side is not None else fee_bps_per_side
        )
        self.slippage_bps = slippage_bps_per_side
        self.allow_short = allow_short
        self.max_open_positions = max_open_positions
        self._peak_equity = initial_balance
        self._max_drawdown_pct = 0.0
        self._executed_signal_ids: set[str] = set()
        self._positions: dict[str, Position] = {}
        self._open_records: dict[str, PaperTradeRecord] = {}
        self._closed_records: list[PaperTradeRecord] = []
        self._pending_orders: dict[str, PaperPendingOrder] = {}
        self._orders: list[PaperOrderRecord] = []

    @staticmethod
    def _d(val: float) -> Decimal:
        return Decimal(str(val))

    def _reserved_capital(self) -> float:
        total = Decimal("0")
        for pend in self._pending_orders.values():
            if pend.limit_price is not None:
                total += self._d(pend.limit_price) * self._d(pend.quantity)
        return round(float(total), 4)

    def _fill_price(
        self, ref_price: float, side: OrderSide, *, apply_slippage: bool = True
    ) -> float:
        if not apply_slippage:
            return round(ref_price, 6)
        slip = self._d(self.slippage_bps) / Decimal("10000")
        factor = Decimal("1") + slip if side == OrderSide.BUY else Decimal("1") - slip
        return round(float(self._d(ref_price) * factor), 6)

    @staticmethod
    def _validate_sl_tp(
        *,
        side: OrderSide,
        ref_price: float,
        stop_loss: float | None,
        take_profit: float | None,
    ) -> None:
        if stop_loss is not None:
            if stop_loss <= 0:
                raise PaperTradingError(
                    "Stop-loss must be positive.", context={"stop_loss": stop_loss}
                )
            if side == OrderSide.BUY and stop_loss >= ref_price:
                raise PaperTradingError(
                    "BUY stop-loss must be below entry price.",
                    context={"entry": ref_price, "stop_loss": stop_loss},
                )
            if side == OrderSide.SELL and stop_loss <= ref_price:
                raise PaperTradingError(
                    "SELL stop-loss must be above entry price.",
                    context={"entry": ref_price, "stop_loss": stop_loss},
                )
        if take_profit is not None:
            if take_profit <= 0:
                raise PaperTradingError(
                    "Take-profit must be positive.", context={"take_profit": take_profit}
                )
            if side == OrderSide.BUY and take_profit <= ref_price:
                raise PaperTradingError(
                    "BUY take-profit must be above entry price.",
                    context={"entry": ref_price, "take_profit": take_profit},
                )
            if side == OrderSide.SELL and take_profit >= ref_price:
                raise PaperTradingError(
                    "SELL take-profit must be below entry price.",
                    context={"entry": ref_price, "take_profit": take_profit},
                )

    def _update_drawdown(self) -> None:
        eq = self.portfolio_report().total_equity
        if eq > self._peak_equity:
            self._peak_equity = eq
        if self._peak_equity > 0:
            dd = ((self._peak_equity - eq) / self._peak_equity) * 100.0
            self._max_drawdown_pct = max(self._max_drawdown_pct, round(dd, 4))

    def _open_position(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: float,
        ref_price: float,
        stop_loss: float | None,
        take_profit: float | None,
        client_order_id: str,
        signal_id: str | None = None,
        fill_ratio: float = 1.0,
        order_type: OrderType = OrderType.MARKET,
        is_maker: bool = False,
        existing_order_id: str | None = None,
    ) -> OrderResult:
        now = datetime.now(tz=UTC)
        oid = existing_order_id or f"sim-{uuid.uuid4().hex[:10]}"

        def _reject(msg: str, ctx: dict[str, object] | None = None) -> None:
            self._orders.append(
                PaperOrderRecord(
                    order_id=oid,
                    signal_id=signal_id,
                    symbol=symbol,
                    side=side,
                    order_type=order_type,
                    requested_quantity=quantity,
                    executed_quantity=0.0,
                    requested_price=ref_price,
                    status=OrderStatus.REJECTED,
                    created_at=now,
                    rejection_reason=msg,
                )
            )
            raise PaperTradingError(msg, context=ctx or {})

        if quantity <= 0:
            _reject("Order quantity must be positive.", {"qty": quantity})
        if not (0.0 < fill_ratio <= 1.0):
            _reject("fill_ratio must be in (0, 1].", {"fill_ratio": fill_ratio})
        if side == OrderSide.SELL and not self.allow_short:
            _reject("Short selling is disabled in paper engine.", {"symbol": symbol})
        if len(self._positions) >= self.max_open_positions:
            _reject(
                "Maximum open simulated positions limit reached.",
                {"max_open_positions": self.max_open_positions},
            )
        if symbol in self._positions:
            _reject("Simulated position already open for symbol.", {"symbol": symbol})
        if signal_id and signal_id in self._executed_signal_ids:
            _reject("Duplicate signal_id rejected in paper engine.", {"signal_id": signal_id})
        try:
            self._validate_sl_tp(
                side=side, ref_price=ref_price, stop_loss=stop_loss, take_profit=take_profit
            )
        except PaperTradingError as exc:
            _reject(exc.message, exc.context)

        actual_qty = round(float(self._d(quantity) * self._d(fill_ratio)), 6)
        fill_p = self._fill_price(ref_price, side, apply_slippage=not is_maker)
        notional_d = self._d(fill_p) * self._d(actual_qty)
        active_fee_bps = self.maker_fee_bps if is_maker else self.fee_bps
        fee_d = notional_d * (self._d(active_fee_bps) / Decimal("10000"))
        fee = round(float(fee_d), 4)
        slippage_cost = round(
            float(abs(self._d(fill_p) - self._d(ref_price)) * self._d(actual_qty)), 4
        )

        avail_cash = self.cash_balance - (0.0 if existing_order_id else self._reserved_capital())
        if float(notional_d + fee_d) > avail_cash:
            _reject(
                "Insufficient simulated cash/collateral balance.",
                {"required": float(notional_d + fee_d), "available": avail_cash},
            )

        cash_d = self._d(self.cash_balance) - fee_d
        if side == OrderSide.BUY:
            cash_d -= notional_d
        else:
            cash_d += notional_d
        self.cash_balance = float(cash_d)

        if signal_id:
            self._executed_signal_ids.add(signal_id)

        pos = Position(
            symbol=symbol,
            side=side,
            quantity=actual_qty,
            entry_price=fill_p,
            current_price=fill_p,
            stop_loss=stop_loss,
            take_profit=take_profit,
            unrealized_pnl=0.0,
            opened_at=now,
        )
        self._positions[symbol] = pos
        rec = PaperTradeRecord(
            trade_id=oid,
            simulated=True,
            symbol=symbol,
            side=side,
            quantity=actual_qty,
            entry_price=fill_p,
            stop_loss=stop_loss,
            take_profit=take_profit,
            fees_paid=fee,
            opened_at=now,
        )
        self._open_records[symbol] = rec

        status = OrderStatus.PARTIALLY_FILLED if fill_ratio < 1.0 else OrderStatus.FILLED
        self._orders.append(
            PaperOrderRecord(
                order_id=oid,
                signal_id=signal_id,
                symbol=symbol,
                side=side,
                order_type=order_type,
                requested_quantity=quantity,
                executed_quantity=actual_qty,
                requested_price=ref_price,
                fill_price=fill_p,
                status=status,
                created_at=now,
                executed_at=now,
                fees=fee,
                slippage=slippage_cost,
            )
        )
        self._update_drawdown()

        return OrderResult(
            order_id=rec.trade_id,
            client_order_id=client_order_id,
            symbol=symbol,
            status=status,
            filled_quantity=actual_qty,
            average_fill_price=fill_p,
            timestamp=now,
            message="SIMULATED paper fill",
        )

    def execute_signal(
        self, signal: TradeSignal, quantity: float, *, fill_ratio: float = 1.0
    ) -> OrderResult:
        """Execute a validated TradeSignal in simulated paper mode."""
        if signal.direction == SignalDirection.NEUTRAL:
            raise PaperTradingError("Cannot execute NEUTRAL signal.")
        side = OrderSide.BUY if signal.direction == SignalDirection.LONG else OrderSide.SELL
        return self._open_position(
            symbol=signal.symbol,
            side=side,
            quantity=quantity,
            ref_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            client_order_id=signal.signal_id,
            signal_id=signal.signal_id,
            fill_ratio=fill_ratio,
        )

    def submit_order(
        self,
        order: OrderRequest,
        *,
        reference_price: float | None = None,
        expires_at: datetime | None = None,
    ) -> OrderResult:
        """Submit MARKET, LIMIT, or STOP paper order."""
        if order.order_type == OrderType.MARKET:
            if reference_price is None or reference_price <= 0:
                raise PaperTradingError("MARKET order requires positive reference_price.")
            return self._open_position(
                symbol=order.symbol,
                side=order.side,
                quantity=order.quantity,
                ref_price=reference_price,
                stop_loss=order.stop_loss,
                take_profit=order.take_profit,
                client_order_id=order.client_order_id,
                signal_id=order.signal_id,
                order_type=OrderType.MARKET,
            )

        if order.limit_price is None or order.limit_price <= 0:
            raise PaperTradingError(
                f"{order.order_type.value} order requires positive limit_price."
            )
        if order.quantity <= 0:
            raise PaperTradingError("Order quantity must be positive.")
        if order.side == OrderSide.SELL and not self.allow_short:
            raise PaperTradingError("Short selling is disabled in paper engine.")
        self._validate_sl_tp(
            side=order.side,
            ref_price=order.limit_price,
            stop_loss=order.stop_loss,
            take_profit=order.take_profit,
        )
        req_notional = float(self._d(order.limit_price) * self._d(order.quantity))
        avail_cash = self.cash_balance - self._reserved_capital()
        if req_notional > avail_cash:
            raise PaperTradingError(
                "Insufficient available simulated cash for resting order.",
                context={"required": req_notional, "available": avail_cash},
            )

        oid = f"sim-ord-{uuid.uuid4().hex[:10]}"
        now = datetime.now(tz=UTC)
        pending = PaperPendingOrder(
            order_id=oid,
            client_order_id=order.client_order_id,
            symbol=order.symbol,
            side=order.side,
            order_type=order.order_type,
            quantity=order.quantity,
            limit_price=order.limit_price,
            stop_loss=order.stop_loss,
            take_profit=order.take_profit,
            signal_id=order.signal_id,
            created_at=now,
            expires_at=expires_at,
        )
        self._pending_orders[oid] = pending
        self._orders.append(
            PaperOrderRecord(
                order_id=oid,
                signal_id=order.signal_id,
                symbol=order.symbol,
                side=order.side,
                order_type=order.order_type,
                requested_quantity=order.quantity,
                requested_price=order.limit_price,
                status=OrderStatus.SUBMITTED,
                created_at=now,
            )
        )
        return OrderResult(
            order_id=oid,
            client_order_id=order.client_order_id,
            symbol=order.symbol,
            status=OrderStatus.SUBMITTED,
            filled_quantity=0.0,
            timestamp=pending.created_at,
            message=f"SIMULATED {order.order_type.value} order resting",
        )

    def cancel_order(self, order_id: str) -> OrderResult:
        pending = self._pending_orders.pop(order_id, None)
        if pending is None:
            raise PaperTradingError("Pending order not found.", context={"order_id": order_id})
        now = datetime.now(tz=UTC)
        self._orders.append(
            PaperOrderRecord(
                order_id=order_id,
                signal_id=pending.signal_id,
                symbol=pending.symbol,
                side=pending.side,
                order_type=pending.order_type,
                requested_quantity=pending.quantity,
                requested_price=pending.limit_price,
                status=OrderStatus.CANCELLED,
                created_at=pending.created_at,
                executed_at=now,
            )
        )
        return OrderResult(
            order_id=order_id,
            client_order_id=pending.client_order_id,
            symbol=pending.symbol,
            status=OrderStatus.CANCELLED,
            filled_quantity=0.0,
            timestamp=now,
            message="SIMULATED order cancelled",
        )

    def process_market_bar(
        self,
        symbol: str,
        *,
        high: float,
        low: float,
        close: float,
        now: datetime | None = None,
    ) -> list[OrderResult]:
        """Expire stale resting orders, trigger LIMIT/STOP orders, and evaluate open SL/TP."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        results: list[OrderResult] = []
        for oid, pend in list(self._pending_orders.items()):
            if pend.symbol != symbol or pend.limit_price is None:
                continue
            if pend.expires_at is not None and ref_now >= pend.expires_at:
                del self._pending_orders[oid]
                self._orders.append(
                    PaperOrderRecord(
                        order_id=oid,
                        signal_id=pend.signal_id,
                        symbol=pend.symbol,
                        side=pend.side,
                        order_type=pend.order_type,
                        requested_quantity=pend.quantity,
                        requested_price=pend.limit_price,
                        status=OrderStatus.EXPIRED,
                        created_at=pend.created_at,
                        executed_at=ref_now,
                    )
                )
                results.append(
                    OrderResult(
                        order_id=oid,
                        client_order_id=pend.client_order_id,
                        symbol=pend.symbol,
                        status=OrderStatus.EXPIRED,
                        filled_quantity=0.0,
                        timestamp=ref_now,
                        message="SIMULATED order expired",
                    )
                )
                continue

            triggered = False
            if pend.order_type == OrderType.LIMIT:
                triggered = (
                    (low <= pend.limit_price)
                    if pend.side == OrderSide.BUY
                    else (high >= pend.limit_price)
                )
            elif pend.order_type == OrderType.STOP:
                triggered = (
                    (high >= pend.limit_price)
                    if pend.side == OrderSide.BUY
                    else (low <= pend.limit_price)
                )
            if triggered:
                del self._pending_orders[oid]
                res = self._open_position(
                    symbol=pend.symbol,
                    side=pend.side,
                    quantity=pend.quantity,
                    ref_price=pend.limit_price,
                    stop_loss=pend.stop_loss,
                    take_profit=pend.take_profit,
                    client_order_id=pend.client_order_id,
                    signal_id=pend.signal_id,
                    order_type=pend.order_type,
                    is_maker=(pend.order_type == OrderType.LIMIT),
                    existing_order_id=oid,
                )
                results.append(res)

        pos_res = self.update_market_price(symbol, close)
        if pos_res is not None:
            results.append(pos_res)
        return results

    def update_market_price(
        self, symbol: str, price: float, *, reason: str = "market_update"
    ) -> OrderResult | None:
        """Mark position to market and trigger simulated SL/TP if hit."""
        if price <= 0:
            raise PaperTradingError("Market price must be positive.")
        pos = self._positions.get(symbol)
        if pos is None:
            return None

        if pos.side == OrderSide.BUY:
            unrealized = (price - pos.entry_price) * pos.quantity
            sl_hit = pos.stop_loss is not None and price <= pos.stop_loss
            tp_hit = pos.take_profit is not None and price >= pos.take_profit
        else:
            unrealized = (pos.entry_price - price) * pos.quantity
            sl_hit = pos.stop_loss is not None and price >= pos.stop_loss
            tp_hit = pos.take_profit is not None and price <= pos.take_profit

        self._positions[symbol] = pos.model_copy(
            update={"current_price": price, "unrealized_pnl": round(unrealized, 2)}
        )
        self._update_drawdown()
        if sl_hit:
            return self.close_position(symbol, exit_price=pos.stop_loss, reason="stop_loss")
        if tp_hit:
            return self.close_position(symbol, exit_price=pos.take_profit, reason="take_profit")
        _ = reason
        return None

    def reduce_position(
        self,
        symbol: str,
        quantity: float,
        *,
        exit_price: float | None = None,
        reason: str = "partial_reduce",
    ) -> OrderResult:
        """Partially reduce or fully close an open simulated position."""
        pos = self._positions.get(symbol)
        rec = self._open_records.get(symbol)
        if pos is None or rec is None:
            raise PaperTradingError(
                "No open simulated position for symbol.", context={"symbol": symbol}
            )
        if quantity <= 0 or quantity > pos.quantity:
            raise PaperTradingError(
                "Reduction quantity must be in (0, open_quantity].",
                context={"requested": quantity, "open": pos.quantity},
            )
        if quantity == pos.quantity:
            return self.close_position(symbol, exit_price=exit_price, reason=reason)

        ref_price = exit_price or pos.current_price or pos.entry_price
        close_side = OrderSide.SELL if pos.side == OrderSide.BUY else OrderSide.BUY
        fill_p = self._fill_price(ref_price, close_side)
        notional = fill_p * quantity
        exit_fee = round(notional * (self.fee_bps / 10_000.0), 4)

        if pos.side == OrderSide.BUY:
            self.cash_balance += notional - exit_fee
            gross_pnl = (fill_p - pos.entry_price) * quantity
        else:
            self.cash_balance -= notional + exit_fee
            gross_pnl = (pos.entry_price - fill_p) * quantity

        net_pnl = round(gross_pnl - exit_fee, 2)
        now = datetime.now(tz=UTC)
        rem_qty = round(pos.quantity - quantity, 6)
        self._positions[symbol] = pos.model_copy(update={"quantity": rem_qty})
        self._open_records[symbol] = rec.model_copy(update={"quantity": rem_qty})
        self._closed_records.append(
            PaperTradeRecord(
                trade_id=f"part-{rec.trade_id}",
                simulated=True,
                symbol=symbol,
                side=pos.side,
                quantity=quantity,
                entry_price=pos.entry_price,
                exit_price=fill_p,
                stop_loss=pos.stop_loss,
                take_profit=pos.take_profit,
                fees_paid=exit_fee,
                realized_pnl=net_pnl,
                status="closed",
                opened_at=rec.opened_at,
                closed_at=now,
                close_reason=reason,
            )
        )
        self._update_drawdown()
        return OrderResult(
            order_id=f"reduce-{rec.trade_id}",
            client_order_id=rec.trade_id,
            symbol=symbol,
            status=OrderStatus.FILLED,
            filled_quantity=quantity,
            average_fill_price=fill_p,
            timestamp=now,
            message=f"SIMULATED partial close ({reason})",
        )

    def close_position(
        self, symbol: str, *, exit_price: float | None = None, reason: str = "manual_close"
    ) -> OrderResult:
        """Close an open simulated position."""
        pos = self._positions.pop(symbol, None)
        rec = self._open_records.pop(symbol, None)
        if pos is None or rec is None:
            raise PaperTradingError(
                "No open simulated position for symbol.", context={"symbol": symbol}
            )

        ref_price = exit_price or pos.current_price or pos.entry_price
        close_side = OrderSide.SELL if pos.side == OrderSide.BUY else OrderSide.BUY
        fill_p = self._fill_price(ref_price, close_side)
        notional = fill_p * pos.quantity
        exit_fee = round(notional * (self.fee_bps / 10_000.0), 4)

        if pos.side == OrderSide.BUY:
            self.cash_balance += notional - exit_fee
            gross_pnl = (fill_p - pos.entry_price) * pos.quantity
        else:
            self.cash_balance -= notional + exit_fee
            gross_pnl = (pos.entry_price - fill_p) * pos.quantity

        net_pnl = round(gross_pnl - rec.fees_paid - exit_fee, 2)
        now = datetime.now(tz=UTC)
        duration_sec = max((now - rec.opened_at).total_seconds(), 0.0)
        closed_rec = rec.model_copy(
            update={
                "exit_price": fill_p,
                "fees_paid": round(rec.fees_paid + exit_fee, 4),
                "realized_pnl": net_pnl,
                "status": "closed",
                "closed_at": now,
                "holding_duration_seconds": round(duration_sec, 2),
                "close_reason": reason,
            }
        )
        self._closed_records.append(closed_rec)
        self._update_drawdown()

        return OrderResult(
            order_id=f"close-{rec.trade_id}",
            client_order_id=rec.trade_id,
            symbol=symbol,
            status=OrderStatus.FILLED,
            filled_quantity=pos.quantity,
            average_fill_price=fill_p,
            timestamp=now,
            message=f"SIMULATED close ({reason})",
        )

    def list_positions(self) -> list[Position]:
        return list(self._positions.values())

    def list_pending_orders(self) -> list[PaperPendingOrder]:
        return list(self._pending_orders.values())

    def portfolio_report(self) -> PaperPortfolioReport:
        unrealized = sum(p.unrealized_pnl for p in self._positions.values())
        realized = sum(r.realized_pnl for r in self._closed_records)
        fees = sum(r.fees_paid for r in self._closed_records) + sum(
            r.fees_paid for r in self._open_records.values()
        )
        exposure = sum(
            abs((p.current_price or p.entry_price) * p.quantity) for p in self._positions.values()
        )
        open_market_val = sum(
            (p.current_price or p.entry_price)
            * p.quantity
            * (1.0 if p.side == OrderSide.BUY else -1.0)
            for p in self._positions.values()
        )
        reserved = self._reserved_capital()
        avail_cash = round(self.cash_balance - reserved, 2)
        total_eq = round(self.cash_balance + open_market_val, 2)
        return PaperPortfolioReport(
            simulated=True,
            initial_balance=self.initial_balance,
            cash_balance=round(self.cash_balance, 2),
            available_cash=avail_cash,
            reserved_capital=round(reserved, 2),
            used_margin=0.0,
            total_equity=total_eq,
            realized_pnl=round(realized, 2),
            unrealized_pnl=round(unrealized, 2),
            total_fees_paid=round(fees, 4),
            exposure_value=round(exposure, 2),
            peak_equity=round(self._peak_equity, 2),
            max_drawdown_pct=self._max_drawdown_pct,
            open_positions_count=len(self._positions),
            pending_orders_count=len(self._pending_orders),
            closed_trades_count=len(self._closed_records),
            open_positions=self.list_positions(),
            trade_history=list(self._closed_records) + list(self._open_records.values()),
            order_history=list(self._orders),
        )

    def save_state(self, path: Path) -> None:
        """Atomically persist paper state with .bak backup so restarts never lose data."""
        snap = _PaperStateSnapshot(
            initial_balance=self.initial_balance,
            cash_balance=self.cash_balance,
            fee_bps=self.fee_bps,
            maker_fee_bps=self.maker_fee_bps,
            slippage_bps=self.slippage_bps,
            peak_equity=self._peak_equity,
            max_drawdown_pct=self._max_drawdown_pct,
            executed_signal_ids=sorted(self._executed_signal_ids),
            positions=self._positions,
            open_records=self._open_records,
            closed_records=self._closed_records,
            pending_orders=self._pending_orders,
            orders=self._orders,
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            bak_path = path.with_suffix(f"{path.suffix}.bak")
            bak_path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        tmp_path = path.with_suffix(f"{path.suffix}.tmp")
        tmp_path.write_text(snap.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp_path, path)

    @classmethod
    def load_state(cls, path: Path) -> PaperTradingEngine:
        """Restore PaperTradingEngine from JSON snapshot, falling back to .bak if corrupted."""
        bak_path = path.with_suffix(f"{path.suffix}.bak")
        last_err: Exception | None = None
        for candidate in (path, bak_path):
            if not candidate.is_file():
                continue
            try:
                snap = _PaperStateSnapshot.model_validate_json(
                    candidate.read_text(encoding="utf-8")
                )
                if snap.initial_balance <= 0:
                    raise PaperTradingError("Corrupted paper state: initial_balance <= 0.")
                eng = cls(
                    initial_balance=snap.initial_balance,
                    fee_bps_per_side=snap.fee_bps,
                    maker_fee_bps_per_side=snap.maker_fee_bps,
                    slippage_bps_per_side=snap.slippage_bps,
                )
                eng.cash_balance = snap.cash_balance
                eng._peak_equity = snap.peak_equity
                eng._max_drawdown_pct = snap.max_drawdown_pct
                eng._executed_signal_ids = set(snap.executed_signal_ids)
                eng._positions = snap.positions
                eng._open_records = snap.open_records
                eng._closed_records = snap.closed_records
                eng._pending_orders = snap.pending_orders
                eng._orders = snap.orders
                return eng
            except (ValidationError, ValueError, PaperTradingError) as exc:
                last_err = exc
                continue
        raise PaperTradingError(
            "Failed to load paper trading state (primary and backup invalid or missing).",
            context={"path": str(path)},
        ) from last_err
