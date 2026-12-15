"""Phase 19.3: Advanced Strategy Performance Analytics, Segmentation, and Benchmarks."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime

from pydantic import BaseModel, Field

from trademind.core.models import OHLCVBar, OrderSide
from trademind.execution.backtest.historical import BacktestRecord
from trademind.execution.backtest.metrics import BacktestTrade


class CorePerformanceReport(BaseModel):
    """Core trade-level and return metrics with safe zero-denominator handling."""

    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate_pct: float = 0.0
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    net_profit: float = 0.0
    total_return_pct: float = 0.0
    avg_winning_trade: float = 0.0
    avg_losing_trade: float = 0.0
    avg_reward_to_risk: float | None = None
    profit_factor: float | None = None
    expectancy: float = 0.0
    avg_trade_duration_hours: float = 0.0


class RiskMetricsReport(BaseModel):
    """Drawdown, streak, volatility, and risk-adjusted return ratios."""

    max_drawdown_pct: float = 0.0
    max_drawdown_abs: float = 0.0
    max_drawdown_duration_bars: int = 0
    avg_drawdown_pct: float = 0.0
    largest_loss: float = 0.0
    max_consecutive_losses: int = 0
    max_consecutive_wins: int = 0
    avg_risk_per_trade_pct: float = 0.0
    equity_volatility_pct: float | None = None
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    calmar_ratio: float | None = None
    insufficient_observations_note: str | None = None


class EquityPoint(BaseModel):
    """Point-in-time equity, drawdown, and capital utilization snapshot."""

    step: int
    timestamp: datetime | None = None
    equity: float
    realized_pnl: float
    unrealized_pnl: float = 0.0
    peak_equity: float
    drawdown_pct: float
    capital_utilization_pct: float = 0.0


class SegmentPerformance(BaseModel):
    """Segmented performance breakdown with statistical reliability flag."""

    dimension: str
    segment: str
    trade_count: int
    win_rate_pct: float
    net_profit: float
    expectancy: float
    statistically_reliable: bool
    reliability_note: str


class TradeDiagnostics(BaseModel):
    """Best/worst trades, failure patterns, and strategy weakness diagnostics."""

    best_trades: list[BacktestTrade] = Field(default_factory=list)
    worst_trades: list[BacktestTrade] = Field(default_factory=list)
    largest_drawdown_pct: float = 0.0
    poor_performing_conditions: list[str] = Field(default_factory=list)
    common_losing_patterns: list[str] = Field(default_factory=list)
    strategy_weaknesses: list[str] = Field(default_factory=list)
    repeated_signal_failures: list[str] = Field(default_factory=list)


class BenchmarkComparison(BaseModel):
    """Same-period comparison against buy-and-hold, simple trend, and cash."""

    evaluation_period: str
    strategy_return_pct: float
    buy_and_hold_return_pct: float | None = None
    simple_trend_baseline_return_pct: float | None = None
    cash_baseline_return_pct: float = 0.0
    excess_vs_buy_and_hold_pct: float | None = None
    excess_vs_cash_pct: float
    assumptions: list[str] = Field(default_factory=list)


class StatisticalCautionReport(BaseModel):
    """Mandatory sample-size, bias, and statistical disclaimers."""

    trade_sample_size: int
    data_coverage_bars: int
    evaluation_period: str
    confidence_limitations: list[str] = Field(default_factory=list)
    fee_slippage_sensitivity: str
    survivorship_bias_warning: str
    selection_bias_warning: str
    non_guarantee_disclaimer: str = (
        "Historical backtest performance is simulated and does NOT guarantee future returns."
    )


class AdvancedPerformanceReport(BaseModel):
    """Complete Phase 19.3 strategy performance evaluation."""

    backtest_id: str
    core: CorePerformanceReport
    risk: RiskMetricsReport
    equity_curve: list[EquityPoint] = Field(default_factory=list)
    segmentation: list[SegmentPerformance] = Field(default_factory=list)
    diagnostics: TradeDiagnostics
    benchmark: BenchmarkComparison
    caution: StatisticalCautionReport


def _session_label(dt: datetime) -> str:
    hr = dt.hour
    if 0 <= hr < 8:
        return "asia_00_08_utc"
    if 8 <= hr < 13:
        return "london_08_13_utc"
    if 13 <= hr < 17:
        return "ny_london_overlap_13_17_utc"
    if 17 <= hr < 22:
        return "new_york_17_22_utc"
    return "rollover_22_24_utc"


class PerformanceAnalyticsEngine:
    """Computes comprehensive, statistically cautious performance analytics."""

    def __init__(
        self,
        *,
        min_risk_metric_observations: int = 5,
        min_segment_trades: int = 10,
    ) -> None:
        self._min_obs = min_risk_metric_observations
        self._min_seg = min_segment_trades

    def analyze(
        self,
        record: BacktestRecord,
        *,
        bars: list[OHLCVBar] | None = None,
        trade_metadata: dict[int, dict[str, str]] | None = None,
    ) -> AdvancedPerformanceReport:
        """Evaluate a BacktestRecord and optional underlying OHLCV bars."""
        trades = record.result.trades
        curve = record.result.equity_curve
        init_cap = record.result.initial_capital
        final_eq = record.result.final_equity
        periods_per_year = record.configuration.periods_per_year

        core = self._compute_core(trades, init_cap=init_cap, final_eq=final_eq)
        risk = self._compute_risk(
            trades,
            curve,
            init_cap=init_cap,
            final_eq=final_eq,
            periods_per_year=periods_per_year,
        )
        eq_points = self._build_equity_points(curve, init_cap=init_cap, bars=bars)
        segments = self._compute_segmentation(record, trade_metadata=trade_metadata)
        diagnostics = self._compute_diagnostics(record, risk=risk, segments=segments)
        benchmark = self._compute_benchmark(
            record,
            bars=bars,
            strategy_return_pct=core.total_return_pct,
        )
        caution = self._build_caution(record, core=core)

        return AdvancedPerformanceReport(
            backtest_id=record.backtest_id,
            core=core,
            risk=risk,
            equity_curve=eq_points,
            segmentation=segments,
            diagnostics=diagnostics,
            benchmark=benchmark,
            caution=caution,
        )

    def _compute_core(
        self,
        trades: list[BacktestTrade],
        *,
        init_cap: float,
        final_eq: float,
    ) -> CorePerformanceReport:
        total = len(trades)
        total_ret_pct = ((final_eq - init_cap) / init_cap * 100.0) if init_cap > 0 else 0.0
        if total == 0:
            return CorePerformanceReport(total_return_pct=round(total_ret_pct, 4))

        wins = [t for t in trades if t.net_pnl > 0]
        losses = [t for t in trades if t.net_pnl <= 0]
        gross_profit = sum(t.net_pnl for t in wins)
        gross_loss = abs(sum(t.net_pnl for t in losses))
        net_profit = gross_profit - gross_loss
        win_rate = (len(wins) / total) * 100.0
        avg_win = (gross_profit / len(wins)) if wins else 0.0
        avg_loss = (gross_loss / len(losses)) if losses else 0.0
        avg_rr = (avg_win / avg_loss) if (avg_win > 0 and avg_loss > 0) else None
        pf = (gross_profit / gross_loss) if gross_loss > 0 else None
        expectancy = net_profit / total
        durations = [
            max(0.0, (t.exit_time - t.entry_time).total_seconds() / 3600.0) for t in trades
        ]
        avg_dur = sum(durations) / total

        return CorePerformanceReport(
            total_trades=total,
            winning_trades=len(wins),
            losing_trades=len(losses),
            win_rate_pct=round(win_rate, 2),
            gross_profit=round(gross_profit, 2),
            gross_loss=round(gross_loss, 2),
            net_profit=round(net_profit, 2),
            total_return_pct=round(total_ret_pct, 4),
            avg_winning_trade=round(avg_win, 2),
            avg_losing_trade=round(avg_loss, 2),
            avg_reward_to_risk=round(avg_rr, 4) if avg_rr is not None else None,
            profit_factor=round(pf, 4) if pf is not None else None,
            expectancy=round(expectancy, 2),
            avg_trade_duration_hours=round(avg_dur, 2),
        )

    def _compute_risk(
        self,
        trades: list[BacktestTrade],
        curve: list[float],
        *,
        init_cap: float,
        final_eq: float,
        periods_per_year: int,
    ) -> RiskMetricsReport:
        if not curve:
            return RiskMetricsReport(
                insufficient_observations_note="Empty equity curve; risk metrics unavailable."
            )

        peak = curve[0]
        max_dd_pct = 0.0
        max_dd_abs = 0.0
        dd_series: list[float] = []
        cur_dd_dur = 0
        max_dd_dur = 0
        for eq in curve:
            if eq >= peak:
                peak = eq
                cur_dd_dur = 0
            else:
                cur_dd_dur += 1
                max_dd_dur = max(max_dd_dur, cur_dd_dur)
            dd_abs = max(0.0, peak - eq)
            dd_pct = (dd_abs / peak * 100.0) if peak > 0 else 0.0
            dd_series.append(dd_pct)
            max_dd_abs = max(max_dd_abs, dd_abs)
            max_dd_pct = max(max_dd_pct, dd_pct)

        avg_dd = sum(dd_series) / len(dd_series)

        # Streaks & largest loss
        max_wins = 0
        max_losses = 0
        cur_w = 0
        cur_l = 0
        largest_loss = 0.0
        risk_pcts: list[float] = []
        for t in trades:
            if t.net_pnl > 0:
                cur_w += 1
                cur_l = 0
                max_wins = max(max_wins, cur_w)
            else:
                cur_l += 1
                cur_w = 0
                max_losses = max(max_losses, cur_l)
                largest_loss = min(largest_loss, t.net_pnl)
            if init_cap > 0 and t.stop_loss > 0:
                risk_amt = abs(t.entry_price - t.stop_loss) * t.quantity
                risk_pcts.append(risk_amt / init_cap * 100.0)

        avg_risk_pct = (sum(risk_pcts) / len(risk_pcts)) if risk_pcts else 0.0

        returns: list[float] = []
        for idx in range(1, len(curve)):
            if curve[idx - 1] > 0:
                returns.append((curve[idx] - curve[idx - 1]) / curve[idx - 1])

        note: str | None = None
        eq_vol: float | None = None
        sharpe: float | None = None
        sortino: float | None = None
        calmar: float | None = None

        if len(returns) < self._min_obs or len(trades) < self._min_obs:
            note = (
                f"Insufficient observations (trades={len(trades)}, return_bars={len(returns)} "
                f"< {self._min_obs}) for reliable Sharpe/Sortino/Calmar/volatility."
            )
        else:
            mean_r = sum(returns) / len(returns)
            var = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
            std = math.sqrt(var)
            if std > 0:
                eq_vol = round(std * math.sqrt(periods_per_year) * 100.0, 4)
                sharpe = round((mean_r / std) * math.sqrt(periods_per_year), 4)
            downside = [min(0.0, r) ** 2 for r in returns]
            down_dev = math.sqrt(sum(downside) / len(returns))
            if down_dev > 0:
                sortino = round((mean_r / down_dev) * math.sqrt(periods_per_year), 4)
            if max_dd_pct > 0 and init_cap > 0:
                total_ret = (final_eq - init_cap) / init_cap
                ann_ret_pct = total_ret * (periods_per_year / max(1, len(returns))) * 100.0
                calmar = round(ann_ret_pct / max_dd_pct, 4)

        return RiskMetricsReport(
            max_drawdown_pct=round(max_dd_pct, 4),
            max_drawdown_abs=round(max_dd_abs, 2),
            max_drawdown_duration_bars=max_dd_dur,
            avg_drawdown_pct=round(avg_dd, 4),
            largest_loss=round(abs(largest_loss), 2),
            max_consecutive_losses=max_losses,
            max_consecutive_wins=max_wins,
            avg_risk_per_trade_pct=round(avg_risk_pct, 4),
            equity_volatility_pct=eq_vol,
            sharpe_ratio=sharpe,
            sortino_ratio=sortino,
            calmar_ratio=calmar,
            insufficient_observations_note=note,
        )

    def _build_equity_points(
        self,
        curve: list[float],
        *,
        init_cap: float,
        bars: list[OHLCVBar] | None,
    ) -> list[EquityPoint]:
        points: list[EquityPoint] = []
        peak = curve[0] if curve else init_cap
        for idx, eq in enumerate(curve):
            if eq > peak:
                peak = eq
            dd_pct = ((peak - eq) / peak * 100.0) if peak > 0 else 0.0
            ts = bars[idx - 1].timestamp if (bars and 0 < idx <= len(bars)) else None
            points.append(
                EquityPoint(
                    step=idx,
                    timestamp=ts,
                    equity=round(eq, 2),
                    realized_pnl=round(eq - init_cap, 2),
                    unrealized_pnl=0.0,
                    peak_equity=round(peak, 2),
                    drawdown_pct=round(dd_pct, 4),
                    capital_utilization_pct=0.0,
                )
            )
        return points

    def _compute_segmentation(
        self,
        record: BacktestRecord,
        *,
        trade_metadata: dict[int, dict[str, str]] | None,
    ) -> list[SegmentPerformance]:
        trades = record.result.trades
        if not trades:
            return []

        buckets: dict[tuple[str, str], list[BacktestTrade]] = defaultdict(list)
        cfg = record.configuration
        for idx, t in enumerate(trades):
            buckets[("instrument", t.symbol)].append(t)
            buckets[("market", cfg.asset_class.value)].append(t)
            buckets[("timeframe", cfg.timeframe.value)].append(t)
            buckets[("strategy", record.strategy_name)].append(t)
            buckets[("direction", "long" if t.side == OrderSide.BUY else "short")].append(t)
            buckets[("trading_session", _session_label(t.entry_time))].append(t)
            buckets[("month_year", t.entry_time.strftime("%Y-%m"))].append(t)
            if trade_metadata and idx in trade_metadata:
                meta = trade_metadata[idx]
                if "regime" in meta:
                    buckets[("market_regime", meta["regime"])].append(t)
                if "volatility" in meta:
                    buckets[("volatility_condition", meta["volatility"])].append(t)

        results: list[SegmentPerformance] = []
        for (dim, seg), group in sorted(buckets.items()):
            cnt = len(group)
            wins = sum(1 for t in group if t.net_pnl > 0)
            net = sum(t.net_pnl for t in group)
            reliable = cnt >= self._min_seg
            note = (
                "Sufficient segment sample."
                if reliable
                else (
                    f"Sample size ({cnt} < {self._min_seg}) is too small for "
                    "statistical reliability."
                )
            )
            results.append(
                SegmentPerformance(
                    dimension=dim,
                    segment=seg,
                    trade_count=cnt,
                    win_rate_pct=round(wins / cnt * 100.0, 2),
                    net_profit=round(net, 2),
                    expectancy=round(net / cnt, 2),
                    statistically_reliable=reliable,
                    reliability_note=note,
                )
            )
        return results

    def _compute_diagnostics(
        self,
        record: BacktestRecord,
        *,
        risk: RiskMetricsReport,
        segments: list[SegmentPerformance],
    ) -> TradeDiagnostics:
        trades = record.result.trades
        by_pnl = sorted(trades, key=lambda t: t.net_pnl, reverse=True)
        best = by_pnl[:3]
        worst = list(reversed(by_pnl[-3:])) if trades else []

        poor_conds: list[str] = [
            f"{s.dimension}={s.segment} (net={s.net_profit:.2f}, n={s.trade_count})"
            for s in segments
            if s.net_profit < 0
        ]
        losing_patterns: list[str] = []
        weaknesses: list[str] = []
        repeated_failures: list[str] = []

        loss_reasons: dict[str, int] = defaultdict(int)
        for t in trades:
            if t.net_pnl <= 0:
                loss_reasons[t.exit_reason] += 1
        for reason, cnt in loss_reasons.items():
            if cnt >= 2:
                losing_patterns.append(f"Repeated losing exit '{reason}' ({cnt} trades).")
            if reason == "gap_stop_loss":
                weaknesses.append("Exposed to overnight/session gap-through-stop risk.")

        if record.ambiguous_bars_count > 0:
            weaknesses.append(
                f"{record.ambiguous_bars_count} trade(s) experienced intrabar SL/TP ambiguity."
            )
        if record.rejected_orders:
            repeated_failures.append(
                f"{len(record.rejected_orders)} order(s) rejected during sizing/margin checks."
            )

        return TradeDiagnostics(
            best_trades=best,
            worst_trades=worst,
            largest_drawdown_pct=risk.max_drawdown_pct,
            poor_performing_conditions=poor_conds,
            common_losing_patterns=losing_patterns,
            strategy_weaknesses=weaknesses,
            repeated_signal_failures=repeated_failures,
        )

    def _compute_benchmark(
        self,
        record: BacktestRecord,
        *,
        bars: list[OHLCVBar] | None,
        strategy_return_pct: float,
    ) -> BenchmarkComparison:
        period = f"{record.date_range.get('start')} -> {record.date_range.get('end')}"
        assumptions = [
            "Cash baseline assumes 0.0% risk-free yield.",
            "Benchmarks cover the exact same bar range without lookahead.",
        ]
        bh_ret: float | None = None
        trend_ret: float | None = None
        excess_bh: float | None = None

        if bars and len(bars) >= 2 and bars[0].open > 0:
            bh_ret = round(((bars[-1].close - bars[0].open) / bars[0].open) * 100.0, 4)
            excess_bh = round(strategy_return_pct - bh_ret, 4)
            assumptions.append("Buy-and-hold enters at bars[0].open and marks at bars[-1].close.")

            # Simple causal 20-bar SMA trend baseline (invested on bar i+1 if close[i] > sma20[i])
            if len(bars) >= 22:
                eq = 1.0
                for idx in range(20, len(bars) - 1):
                    sma20 = sum(b.close for b in bars[idx - 19 : idx + 1]) / 20.0
                    if bars[idx].close > sma20 and bars[idx + 1].open > 0:
                        bar_ret = (bars[idx + 1].close - bars[idx + 1].open) / bars[idx + 1].open
                        eq *= 1.0 + bar_ret
                trend_ret = round((eq - 1.0) * 100.0, 4)
                assumptions.append("Simple trend baseline: 20-SMA causal next-bar open->close.")

        return BenchmarkComparison(
            evaluation_period=period,
            strategy_return_pct=strategy_return_pct,
            buy_and_hold_return_pct=bh_ret,
            simple_trend_baseline_return_pct=trend_ret,
            cash_baseline_return_pct=0.0,
            excess_vs_buy_and_hold_pct=excess_bh,
            excess_vs_cash_pct=round(strategy_return_pct, 4),
            assumptions=assumptions,
        )

    def _build_caution(
        self,
        record: BacktestRecord,
        *,
        core: CorePerformanceReport,
    ) -> StatisticalCautionReport:
        period = f"{record.date_range.get('start')} -> {record.date_range.get('end')}"
        lims: list[str] = []
        if core.total_trades < 30:
            lims.append(
                f"Low sample size ({core.total_trades} trades < 30); results have high variance."
            )
        if record.coverage.missing_candle_gaps > 0:
            lims.append(f"Dataset has {record.coverage.missing_candle_gaps} missing candle gap(s).")
        return StatisticalCautionReport(
            trade_sample_size=core.total_trades,
            data_coverage_bars=record.coverage.valid_closed_bars,
            evaluation_period=period,
            confidence_limitations=lims,
            fee_slippage_sensitivity=(
                "High-frequency or tight-target strategies are sensitive to spread, "
                "slippage, and commission assumptions."
            ),
            survivorship_bias_warning=(
                "Single-instrument or currently active symbol datasets may omit delisted or "
                "failed instruments (survivorship bias)."
            ),
            selection_bias_warning=(
                "Evaluating multiple strategies or parameters on the same sample risks "
                "selection/overfitting bias without out-of-sample walk-forward testing."
            ),
        )
