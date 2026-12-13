"""Causal event-driven BacktestEngine with walk-forward and friction modeling."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from trademind.core.exceptions import ExecutionError
from trademind.core.models import OHLCVBar, OrderSide
from trademind.execution.backtest.metrics import (
    BacktestResult,
    BacktestTrade,
    WalkForwardResult,
    compute_performance_metrics,
)


@dataclass(frozen=True)
class BacktestOrderIntent:
    """Signal emitted at bar t close to be filled at bar t+1 open (no look-ahead)."""

    side: OrderSide
    quantity: float
    stop_loss: float
    take_profit: float


@dataclass(frozen=True)
class BacktestConfig:
    """Configuration for realistic transaction costs, spread, slippage, and partial fills."""

    initial_capital: float = 100_000.0
    fee_bps_per_side: float = 5.0
    slippage_bps_per_side: float = 3.0
    spread_bps: float = 2.0
    max_bar_volume_participation: float = 0.10  # Caps fill at 10% of bar volume (partial fill)
    periods_per_year: int = 252


StrategyCallback = Callable[[list[OHLCVBar]], BacktestOrderIntent | None]


class BacktestEngine:
    """Causal historical simulator preventing look-ahead bias and unrealistic fills."""

    def __init__(self, config: BacktestConfig | None = None) -> None:
        self.config = config or BacktestConfig()

    def _apply_entry_friction(self, price: float, side: OrderSide) -> float:
        total_bps = (self.config.spread_bps / 2.0) + self.config.slippage_bps_per_side
        mult = (
            1.0 + (total_bps / 10_000.0) if side == OrderSide.BUY else 1.0 - (total_bps / 10_000.0)
        )
        return price * mult

    def _apply_exit_friction(self, price: float, side: OrderSide) -> float:
        total_bps = (self.config.spread_bps / 2.0) + self.config.slippage_bps_per_side
        # Closing a BUY sells at bid - slippage; closing a SELL buys at ask + slippage
        mult = (
            1.0 - (total_bps / 10_000.0) if side == OrderSide.BUY else 1.0 + (total_bps / 10_000.0)
        )
        return price * mult

    def run(self, bars: list[OHLCVBar], strategy: StrategyCallback) -> BacktestResult:
        """Simulate strategy over chronological bars with next-bar-open execution."""
        if len(bars) < 3:
            raise ExecutionError("Backtest requires at least 3 historical bars.")

        ordered = sorted(bars, key=lambda b: b.timestamp)
        equity = self.config.initial_capital
        equity_curve = [equity]
        trades: list[BacktestTrade] = []

        pending: BacktestOrderIntent | None = None
        open_pos: dict[str, object] | None = None

        for i, bar in enumerate(ordered):
            # 1. Fill pending order at current bar's open (no look-ahead!)
            if pending is not None and open_pos is None:
                max_fill_qty = (
                    bar.volume * self.config.max_bar_volume_participation
                    if bar.volume > 0
                    else pending.quantity
                )
                filled_qty = min(pending.quantity, max_fill_qty)
                if filled_qty > 0:
                    fill_price = self._apply_entry_friction(bar.open, pending.side)
                    open_pos = {
                        "side": pending.side,
                        "qty": filled_qty,
                        "entry_price": fill_price,
                        "entry_time": bar.timestamp,
                        "stop_loss": pending.stop_loss,
                        "take_profit": pending.take_profit,
                    }
                pending = None

            # 2. Check stop-loss and take-profit intrabar (conservative: stop-loss checked first)
            if open_pos is not None:
                side = open_pos["side"]
                qty = float(open_pos["qty"])  # type: ignore[arg-type]
                entry_p = float(open_pos["entry_price"])  # type: ignore[arg-type]
                sl = float(open_pos["stop_loss"])  # type: ignore[arg-type]
                tp = float(open_pos["take_profit"])  # type: ignore[arg-type]
                assert isinstance(side, OrderSide)

                exit_price: float | None = None
                exit_reason = ""
                if side == OrderSide.BUY:
                    if bar.low <= sl:
                        exit_price = self._apply_exit_friction(sl, side)
                        exit_reason = "stop_loss"
                    elif bar.high >= tp:
                        exit_price = self._apply_exit_friction(tp, side)
                        exit_reason = "take_profit"
                else:
                    if bar.high >= sl:
                        exit_price = self._apply_exit_friction(sl, side)
                        exit_reason = "stop_loss"
                    elif bar.low <= tp:
                        exit_price = self._apply_exit_friction(tp, side)
                        exit_reason = "take_profit"

                if exit_price is not None:
                    gross = (
                        (exit_price - entry_p) * qty
                        if side == OrderSide.BUY
                        else (entry_p - exit_price) * qty
                    )
                    fees = ((entry_p + exit_price) * qty) * (
                        self.config.fee_bps_per_side / 10_000.0
                    )
                    net = gross - fees
                    risk_per_unit = abs(entry_p - sl)
                    r_mult = (net / (risk_per_unit * qty)) if risk_per_unit > 0 and qty > 0 else 0.0
                    equity += net
                    trades.append(
                        BacktestTrade(
                            symbol=bar.symbol,
                            side=side,
                            entry_time=open_pos["entry_time"],  # type: ignore[arg-type]
                            exit_time=bar.timestamp,
                            entry_price=round(entry_p, 6),
                            exit_price=round(exit_price, 6),
                            quantity=round(qty, 6),
                            stop_loss=sl,
                            take_profit=tp,
                            gross_pnl=round(gross, 2),
                            fees_and_slippage=round(fees, 2),
                            net_pnl=round(net, 2),
                            r_multiple=round(r_mult, 4),
                            exit_reason=exit_reason,
                        )
                    )
                    open_pos = None

            if open_pos is not None:
                side_m = open_pos["side"]
                qty_m = float(open_pos["qty"])  # type: ignore[arg-type]
                entry_m = float(open_pos["entry_price"])  # type: ignore[arg-type]
                assert isinstance(side_m, OrderSide)
                unrealized = (
                    (bar.close - entry_m) * qty_m
                    if side_m == OrderSide.BUY
                    else (entry_m - bar.close) * qty_m
                )
                equity_curve.append(round(equity + unrealized, 2))
            else:
                equity_curve.append(round(equity, 2))

            # 3. Generate signal using ONLY bars[:i+1] (strictly causal)
            if open_pos is None and pending is None and i < len(ordered) - 1:
                intent = strategy(ordered[: i + 1])
                if intent is not None and intent.quantity > 0:
                    pending = intent

        # Close any remaining open position at final bar close
        if open_pos is not None:
            last_bar = ordered[-1]
            side = open_pos["side"]
            qty = float(open_pos["qty"])  # type: ignore[arg-type]
            entry_p = float(open_pos["entry_price"])  # type: ignore[arg-type]
            sl = float(open_pos["stop_loss"])  # type: ignore[arg-type]
            tp = float(open_pos["take_profit"])  # type: ignore[arg-type]
            assert isinstance(side, OrderSide)
            exit_p = self._apply_exit_friction(last_bar.close, side)
            gross = (exit_p - entry_p) * qty if side == OrderSide.BUY else (entry_p - exit_p) * qty
            fees = ((entry_p + exit_p) * qty) * (self.config.fee_bps_per_side / 10_000.0)
            net = gross - fees
            risk_per_unit = abs(entry_p - sl)
            r_mult = (net / (risk_per_unit * qty)) if risk_per_unit > 0 and qty > 0 else 0.0
            equity += net
            equity_curve[-1] = round(equity, 2)
            trades.append(
                BacktestTrade(
                    symbol=last_bar.symbol,
                    side=side,
                    entry_time=open_pos["entry_time"],  # type: ignore[arg-type]
                    exit_time=last_bar.timestamp,
                    entry_price=round(entry_p, 6),
                    exit_price=round(exit_p, 6),
                    quantity=round(qty, 6),
                    stop_loss=sl,
                    take_profit=tp,
                    gross_pnl=round(gross, 2),
                    fees_and_slippage=round(fees, 2),
                    net_pnl=round(net, 2),
                    r_multiple=round(r_mult, 4),
                    exit_reason="end_of_data",
                )
            )

        metrics = compute_performance_metrics(
            trades,
            equity_curve,
            bars_processed=len(ordered),
            periods_per_year=self.config.periods_per_year,
        )
        return BacktestResult(
            simulated=True,
            initial_capital=self.config.initial_capital,
            final_equity=round(equity, 2),
            bars_processed=len(ordered),
            trades=trades,
            equity_curve=equity_curve,
            metrics=metrics,
            notes=[
                "Causal simulation: signals evaluated on bar t close, filled at bar t+1 open.",
                "Conservative intrabar assumption: stop-loss checked before take-profit.",
            ],
        )

    def run_walk_forward(
        self,
        bars: list[OHLCVBar],
        strategy_factory: Callable[[list[OHLCVBar]], StrategyCallback],
        *,
        train_size: int,
        test_size: int,
    ) -> WalkForwardResult:
        """Run rolling In-Sample fit -> Out-of-Sample evaluation without data leakage."""
        if train_size < 5 or test_size < 3:
            raise ExecutionError("Walk-forward requires train_size >= 5 and test_size >= 3.")
        ordered = sorted(bars, key=lambda b: b.timestamp)
        if len(ordered) < train_size + test_size:
            raise ExecutionError("Insufficient bars for walk-forward split.")

        fold_results: list[BacktestResult] = []
        idx = 0
        while idx + train_size + test_size <= len(ordered):
            train_slice = ordered[idx : idx + train_size]
            test_slice = ordered[idx + train_size : idx + train_size + test_size]
            strategy_fn = strategy_factory(train_slice)
            oos_res = self.run(test_slice, strategy_fn)
            fold_results.append(oos_res)
            idx += test_size

        total_trades = sum(r.metrics.total_trades for r in fold_results)
        total_net = round(sum(r.metrics.net_profit for r in fold_results), 2)
        wins = sum(1 for r in fold_results for t in r.trades if t.net_pnl > 0)
        oos_wr = round((wins / total_trades) * 100.0, 2) if total_trades > 0 else 0.0
        avg_sharpe = (
            round(sum(r.metrics.sharpe_ratio for r in fold_results) / len(fold_results), 4)
            if fold_results
            else 0.0
        )

        return WalkForwardResult(
            folds=len(fold_results),
            oos_trades_total=total_trades,
            oos_net_profit=total_net,
            oos_win_rate=oos_wr,
            oos_avg_sharpe=avg_sharpe,
            fold_results=fold_results,
        )
