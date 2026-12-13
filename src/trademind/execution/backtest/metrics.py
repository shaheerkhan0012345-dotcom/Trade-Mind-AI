"""Performance metrics calculation for backtesting and paper/live evaluation."""

from __future__ import annotations

import math
from datetime import datetime

from pydantic import BaseModel, Field

from trademind.core.models import OrderSide


class BacktestTrade(BaseModel):
    """Completed simulated trade in a backtest."""

    symbol: str
    side: OrderSide
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    quantity: float
    stop_loss: float
    take_profit: float
    gross_pnl: float
    fees_and_slippage: float
    net_pnl: float
    r_multiple: float
    exit_reason: str  # "stop_loss" | "take_profit" | "end_of_data" | "signal_exit"


class PerformanceMetrics(BaseModel):
    """All 12 required backtest & strategy performance metrics."""

    total_trades: int = 0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    expectancy: float = 0.0
    net_profit: float = 0.0
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    average_r_multiple: float = 0.0
    recovery_factor: float = 0.0
    trade_frequency_per_100_bars: float = 0.0


class BacktestResult(BaseModel):
    """Complete backtest simulation result (explicitly marked simulated)."""

    simulated: bool = True
    initial_capital: float
    final_equity: float
    bars_processed: int
    trades: list[BacktestTrade] = Field(default_factory=list)
    equity_curve: list[float] = Field(default_factory=list)
    metrics: PerformanceMetrics
    notes: list[str] = Field(default_factory=list)


class WalkForwardResult(BaseModel):
    """Aggregated out-of-sample walk-forward evaluation."""

    folds: int
    oos_trades_total: int
    oos_net_profit: float
    oos_win_rate: float
    oos_avg_sharpe: float
    fold_results: list[BacktestResult] = Field(default_factory=list)


def compute_performance_metrics(
    trades: list[BacktestTrade],
    equity_curve: list[float],
    *,
    bars_processed: int,
    periods_per_year: int = 252,
) -> PerformanceMetrics:
    """Calculate all 12 performance metrics from completed trades and equity curve."""
    total = len(trades)
    if not equity_curve:
        return PerformanceMetrics()

    # Max drawdown
    peak = equity_curve[0]
    max_dd_pct = 0.0
    max_dd_abs = 0.0
    for eq in equity_curve:
        if eq > peak:
            peak = eq
        if peak > 0:
            dd_abs = peak - eq
            dd_pct = (dd_abs / peak) * 100.0
            max_dd_abs = max(max_dd_abs, dd_abs)
            max_dd_pct = max(max_dd_pct, dd_pct)

    # Periodic returns from equity curve
    returns: list[float] = []
    for i in range(1, len(equity_curve)):
        prev = equity_curve[i - 1]
        if prev > 0:
            returns.append((equity_curve[i] - prev) / prev)

    sharpe = 0.0
    sortino = 0.0
    if len(returns) >= 2:
        mean_ret = sum(returns) / len(returns)
        var = sum((r - mean_ret) ** 2 for r in returns) / (len(returns) - 1)
        std = math.sqrt(var)
        if std > 0:
            sharpe = (mean_ret / std) * math.sqrt(periods_per_year)
        downside = [min(0.0, r) ** 2 for r in returns]
        down_dev = math.sqrt(sum(downside) / len(returns))
        if down_dev > 0:
            sortino = (mean_ret / down_dev) * math.sqrt(periods_per_year)

    if total == 0:
        return PerformanceMetrics(
            max_drawdown_pct=round(max_dd_pct, 4),
            sharpe_ratio=round(sharpe, 4),
            sortino_ratio=round(sortino, 4),
        )

    wins = [t for t in trades if t.net_pnl > 0]
    losses = [t for t in trades if t.net_pnl <= 0]
    gross_profit = sum(t.net_pnl for t in wins)
    gross_loss = abs(sum(t.net_pnl for t in losses))
    net_profit = gross_profit - gross_loss
    win_rate = (len(wins) / total) * 100.0
    profit_factor = (
        (gross_profit / gross_loss) if gross_loss > 0 else (999.0 if gross_profit > 0 else 0.0)
    )
    expectancy = net_profit / total
    avg_r = sum(t.r_multiple for t in trades) / total
    recovery = (net_profit / max_dd_abs) if max_dd_abs > 0 else (999.0 if net_profit > 0 else 0.0)
    freq = (total / bars_processed) * 100.0 if bars_processed > 0 else 0.0

    return PerformanceMetrics(
        total_trades=total,
        win_rate=round(win_rate, 2),
        profit_factor=round(profit_factor, 4),
        expectancy=round(expectancy, 2),
        net_profit=round(net_profit, 2),
        gross_profit=round(gross_profit, 2),
        gross_loss=round(gross_loss, 2),
        max_drawdown_pct=round(max_dd_pct, 4),
        sharpe_ratio=round(sharpe, 4),
        sortino_ratio=round(sortino, 4),
        average_r_multiple=round(avg_r, 4),
        recovery_factor=round(recovery, 4),
        trade_frequency_per_100_bars=round(freq, 2),
    )
