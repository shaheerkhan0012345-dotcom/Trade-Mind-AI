"""Simulated Paper Trading Engine with virtual balance, fees, slippage, and SL/TP."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from trademind.core.exceptions import PaperTradingError
from trademind.core.models import (
    OrderResult,
    OrderSide,
    OrderStatus,
    Position,
    SignalDirection,
    TradeSignal,
)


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
    close_reason: str | None = None


class PaperPortfolioReport(BaseModel):
    """Portfolio summary for simulated paper trading."""

    simulated: bool = True
    cash_balance: float
    total_equity: float
    realized_pnl: float
    unrealized_pnl: float
    open_positions_count: int
    closed_trades_count: int
    open_positions: list[Position] = Field(default_factory=list)
    trade_history: list[PaperTradeRecord] = Field(default_factory=list)


class PaperTradingEngine:
    """Simulated execution engine implementing ExecutionEngine protocol."""

    def __init__(
        self,
        *,
        initial_balance: float = 100_000.0,
        fee_bps_per_side: float = 5.0,
        slippage_bps_per_side: float = 3.0,
    ) -> None:
        if initial_balance <= 0:
            raise PaperTradingError("initial_balance must be positive.")
        self.initial_balance = initial_balance
        self.cash_balance = initial_balance
        self.fee_bps = fee_bps_per_side
        self.slippage_bps = slippage_bps_per_side
        self._positions: dict[str, Position] = {}
        self._open_records: dict[str, PaperTradeRecord] = {}
        self._closed_records: list[PaperTradeRecord] = []

    def _fill_price(self, ref_price: float, side: OrderSide) -> float:
        slip = self.slippage_bps / 10_000.0
        return round(ref_price * (1.0 + slip if side == OrderSide.BUY else 1.0 - slip), 6)

    def execute_signal(self, signal: TradeSignal, quantity: float) -> OrderResult:
        """Execute a validated TradeSignal in simulated paper mode."""
        if quantity <= 0:
            raise PaperTradingError("Order quantity must be positive.", context={"qty": quantity})
        if signal.direction == SignalDirection.NEUTRAL:
            raise PaperTradingError("Cannot execute NEUTRAL signal.")
        if signal.symbol in self._positions:
            raise PaperTradingError(
                "Simulated position already open for symbol.",
                context={"symbol": signal.symbol},
            )

        side = OrderSide.BUY if signal.direction == SignalDirection.LONG else OrderSide.SELL
        fill_p = self._fill_price(signal.entry_price, side)
        notional = fill_p * quantity
        fee = round(notional * (self.fee_bps / 10_000.0), 4)

        if side == OrderSide.BUY and (notional + fee) > self.cash_balance:
            raise PaperTradingError(
                "Insufficient simulated cash balance.",
                context={"required": notional + fee, "available": self.cash_balance},
            )

        self.cash_balance -= fee
        if side == OrderSide.BUY:
            self.cash_balance -= notional
        else:
            self.cash_balance += notional

        now = datetime.now(tz=UTC)
        pos = Position(
            symbol=signal.symbol,
            side=side,
            quantity=quantity,
            entry_price=fill_p,
            current_price=fill_p,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            unrealized_pnl=0.0,
            opened_at=now,
        )
        self._positions[signal.symbol] = pos
        rec = PaperTradeRecord(
            trade_id=f"sim-{uuid.uuid4().hex[:10]}",
            simulated=True,
            symbol=signal.symbol,
            side=side,
            quantity=quantity,
            entry_price=fill_p,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            fees_paid=fee,
            opened_at=now,
        )
        self._open_records[signal.symbol] = rec

        return OrderResult(
            order_id=rec.trade_id,
            client_order_id=signal.signal_id,
            symbol=signal.symbol,
            status=OrderStatus.FILLED,
            filled_quantity=quantity,
            average_fill_price=fill_p,
            timestamp=now,
            message="SIMULATED paper fill",
        )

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
        if sl_hit:
            return self.close_position(symbol, exit_price=pos.stop_loss, reason="stop_loss")
        if tp_hit:
            return self.close_position(symbol, exit_price=pos.take_profit, reason="take_profit")
        _ = reason
        return None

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
        closed_rec = rec.model_copy(
            update={
                "exit_price": fill_p,
                "fees_paid": round(rec.fees_paid + exit_fee, 4),
                "realized_pnl": net_pnl,
                "status": "closed",
                "closed_at": now,
                "close_reason": reason,
            }
        )
        self._closed_records.append(closed_rec)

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

    def portfolio_report(self) -> PaperPortfolioReport:
        unrealized = sum(p.unrealized_pnl for p in self._positions.values())
        realized = sum(r.realized_pnl for r in self._closed_records)
        open_market_val = sum(
            (p.current_price or p.entry_price)
            * p.quantity
            * (1.0 if p.side == OrderSide.BUY else -1.0)
            for p in self._positions.values()
        )
        total_eq = round(self.cash_balance + open_market_val, 2)
        return PaperPortfolioReport(
            simulated=True,
            cash_balance=round(self.cash_balance, 2),
            total_equity=total_eq,
            realized_pnl=round(realized, 2),
            unrealized_pnl=round(unrealized, 2),
            open_positions_count=len(self._positions),
            closed_trades_count=len(self._closed_records),
            open_positions=self.list_positions(),
            trade_history=list(self._closed_records) + list(self._open_records.values()),
        )
