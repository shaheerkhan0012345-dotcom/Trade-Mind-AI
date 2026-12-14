"""Performance analytics separating backtest, forward paper, and live results."""

from __future__ import annotations

import math
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from trademind.execution.paper.engine import PaperOrderRecord, PaperTradeRecord
from trademind.execution.tracking.tracker import (
    SignalLifecycleStatus,
    SignalOutcome,
    SignalRecord,
)
from trademind.intelligence.strategy.schemas import TradeDecision


class ResultCategory(StrEnum):
    HISTORICAL_BACKTEST = "historical_backtest"
    FORWARD_PAPER_TRADING = "forward_paper_trading"
    LIVE_BROKER = "live_broker"


class BreakdownStats(BaseModel):
    count: int = 0
    wins: int = 0
    losses: int = 0
    breakeven: int = 0
    win_rate_pct: float = 0.0
    net_pnl: float = 0.0
    sample_warning: str | None = None


class PaperPerformanceReport(BaseModel):
    """Comprehensive forward paper-trading report with statistical caveats."""

    category: ResultCategory = ResultCategory.FORWARD_PAPER_TRADING
    total_signals: int = 0
    rejected_signals: int = 0
    eligible_signals: int = 0
    executed_paper_trades: int = 0
    open_trades: int = 0
    closed_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    breakeven_trades: int = 0
    win_rate_pct: float = 0.0
    loss_rate_pct: float = 0.0
    net_pnl: float = 0.0
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    profit_factor: float | None = None
    profit_factor_note: str = ""
    average_win: float = 0.0
    average_loss: float = 0.0
    expectancy: float = 0.0
    average_rr: float = 0.0
    average_realized_r: float = 0.0
    max_drawdown_pct: float = 0.0
    average_holding_time_seconds: float = 0.0
    total_fees_paid: float = 0.0
    total_slippage_cost: float = 0.0
    sharpe_ratio: float | None = None
    observation_start: datetime | None = None
    observation_end: datetime | None = None
    sample_size_sufficient: bool = False
    by_asset_class: dict[str, BreakdownStats] = Field(default_factory=dict)
    by_strategy: dict[str, BreakdownStats] = Field(default_factory=dict)
    by_symbol: dict[str, BreakdownStats] = Field(default_factory=dict)
    by_timeframe: dict[str, BreakdownStats] = Field(default_factory=dict)
    by_regime: dict[str, BreakdownStats] = Field(default_factory=dict)
    by_direction: dict[str, BreakdownStats] = Field(default_factory=dict)
    by_confidence_range: dict[str, BreakdownStats] = Field(default_factory=dict)
    data_quality_warnings: list[str] = Field(default_factory=list)
    statistical_caveats: list[str] = Field(default_factory=list)


def _confidence_bucket(score: float) -> str:
    if score >= 0.78:
        return "high (>=0.78)"
    if score >= 0.55:
        return "moderate (0.55-0.77)"
    return "low (<0.55)"


class PerformanceAnalyticsEngine:
    """Computes reproducible forward paper-trading analytics."""

    def analyze_paper_performance(
        self,
        *,
        signals: list[SignalRecord],
        paper_trades: list[PaperTradeRecord],
        order_history: list[PaperOrderRecord] | None = None,
        initial_balance: float = 100_000.0,
        max_drawdown_pct: float = 0.0,
    ) -> PaperPerformanceReport:
        open_trades_list = [t for t in paper_trades if t.status == "open"]
        closed_trades = [t for t in paper_trades if t.status == "closed"]

        wins = [t for t in closed_trades if t.realized_pnl > 0]
        losses = [t for t in closed_trades if t.realized_pnl < 0]
        breakeven = [t for t in closed_trades if t.realized_pnl == 0]

        gross_profit = round(sum(t.realized_pnl for t in wins), 2)
        gross_loss = round(abs(sum(t.realized_pnl for t in losses)), 2)
        net_pnl = round(gross_profit - gross_loss, 2)
        n_closed = len(closed_trades)

        win_rate = round((len(wins) / n_closed) * 100.0, 2) if n_closed > 0 else 0.0
        loss_rate = round((len(losses) / n_closed) * 100.0, 2) if n_closed > 0 else 0.0

        avg_win = round(gross_profit / len(wins), 2) if wins else 0.0
        avg_loss = round(gross_loss / len(losses), 2) if losses else 0.0
        expectancy = (
            round(((len(wins) / n_closed) * avg_win) - ((len(losses) / n_closed) * avg_loss), 2)
            if n_closed > 0
            else 0.0
        )

        if n_closed == 0:
            pf: float | None = None
            pf_note = "Undefined (0 closed trades)."
        elif gross_loss == 0:
            pf = None
            pf_note = (
                "Undefined (0 losing trades; infinite ratio not reported as a finite number)."
                if gross_profit > 0
                else "Undefined (gross profit and gross loss are both 0)."
            )
        else:
            pf = round(gross_profit / gross_loss, 4)
            pf_note = "gross_profit / gross_loss"

        hold_secs = [
            (t.closed_at - t.opened_at).total_seconds()
            for t in closed_trades
            if t.closed_at is not None
        ]
        avg_hold = round(sum(hold_secs) / len(hold_secs), 2) if hold_secs else 0.0

        planned_rrs = [
            s.risk_reward_ratio
            for s in signals
            if s.direction != TradeDecision.NO_TRADE and s.risk_reward_ratio is not None
        ]
        avg_rr = round(sum(planned_rrs) / len(planned_rrs), 4) if planned_rrs else 0.0

        resolved_rs = [
            s.realized_r
            for s in signals
            if s.realized_r is not None
            and s.outcome
            in (SignalOutcome.WIN_TP, SignalOutcome.LOSS_SL, SignalOutcome.AMBIGUOUS_SL_TP)
        ]
        avg_realized_r = round(sum(resolved_rs) / len(resolved_rs), 4) if resolved_rs else 0.0

        total_fees = round(sum(t.fees_paid for t in paper_trades), 4)
        total_slippage = round(sum(o.slippage for o in (order_history or [])), 4)

        rejected_count = sum(
            1
            for s in signals
            if s.direction == TradeDecision.NO_TRADE
            or s.lifecycle_status == SignalLifecycleStatus.REJECTED
            or s.risk_validation == "REJECTED"
        )
        eligible_count = sum(
            1
            for s in signals
            if s.direction != TradeDecision.NO_TRADE and s.risk_validation != "REJECTED"
        )

        timestamps = [s.generated_at for s in signals]
        obs_start = min(timestamps) if timestamps else None
        obs_end = max(timestamps) if timestamps else None

        sharpe: float | None = None
        caveats: list[str] = [
            "Results reflect forward simulated paper trading only "
            "(never mixed with backtest or live)."
        ]
        sample_sufficient = n_closed >= 30
        if not sample_sufficient:
            caveats.append(
                f"Small sample size ({n_closed} closed trades < 30); "
                "metrics are descriptive only and not statistically significant."
            )
        if n_closed >= 20 and initial_balance > 0:
            rets = [t.realized_pnl / initial_balance for t in closed_trades]
            mean_r = sum(rets) / len(rets)
            var_r = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
            std_r = math.sqrt(var_r)
            if std_r > 0:
                sharpe = round((mean_r / std_r) * math.sqrt(len(rets)), 4)

        data_warnings: list[str] = []
        if not signals:
            data_warnings.append("No signal records present.")
        ambiguous_count = sum(1 for s in signals if s.outcome == SignalOutcome.AMBIGUOUS_SL_TP)
        if ambiguous_count:
            data_warnings.append(
                f"{ambiguous_count} signal(s) resolved conservatively as AMBIGUOUS_SL_TP (-1.0R)."
            )

        by_asset: dict[str, BreakdownStats] = {}
        by_strat: dict[str, BreakdownStats] = {}
        by_sym: dict[str, BreakdownStats] = {}
        by_tf: dict[str, BreakdownStats] = {}
        by_reg: dict[str, BreakdownStats] = {}
        by_dir: dict[str, BreakdownStats] = {}
        by_conf: dict[str, BreakdownStats] = {}

        def _accum(bucket: dict[str, BreakdownStats], key: str, pnl: float, is_win: bool) -> None:
            cur = bucket.get(key, BreakdownStats())
            cnt = cur.count + 1
            w = cur.wins + (1 if is_win else 0)
            lo = cur.losses + (0 if is_win else 1)
            np = round(cur.net_pnl + pnl, 2)
            warn = (
                f"Small sample ({cnt} < 30); do not rank strategy on this sample alone."
                if cnt < 30
                else None
            )
            bucket[key] = BreakdownStats(
                count=cnt,
                wins=w,
                losses=lo,
                breakeven=cur.breakeven,
                win_rate_pct=round((w / cnt) * 100.0, 2),
                net_pnl=np,
                sample_warning=warn,
            )

        for sig in signals:
            if sig.outcome in (
                SignalOutcome.WIN_TP,
                SignalOutcome.LOSS_SL,
                SignalOutcome.AMBIGUOUS_SL_TP,
            ):
                is_win = sig.outcome == SignalOutcome.WIN_TP
                pnl = sig.realized_pnl or 0.0
                _accum(by_asset, sig.asset_class.value, pnl, is_win)
                _accum(by_strat, sig.strategy, pnl, is_win)
                _accum(by_sym, sig.symbol, pnl, is_win)
                _accum(by_tf, sig.timeframe.value, pnl, is_win)
                _accum(by_reg, sig.market_regime.value, pnl, is_win)
                _accum(by_dir, sig.direction.value, pnl, is_win)
                _accum(by_conf, _confidence_bucket(sig.confidence_score), pnl, is_win)

        return PaperPerformanceReport(
            category=ResultCategory.FORWARD_PAPER_TRADING,
            total_signals=len(signals),
            rejected_signals=rejected_count,
            eligible_signals=eligible_count,
            executed_paper_trades=n_closed + len(open_trades_list),
            open_trades=len(open_trades_list),
            closed_trades=n_closed,
            winning_trades=len(wins),
            losing_trades=len(losses),
            breakeven_trades=len(breakeven),
            win_rate_pct=win_rate,
            loss_rate_pct=loss_rate,
            net_pnl=net_pnl,
            gross_profit=gross_profit,
            gross_loss=gross_loss,
            profit_factor=pf,
            profit_factor_note=pf_note,
            average_win=avg_win,
            average_loss=avg_loss,
            expectancy=expectancy,
            average_rr=avg_rr,
            average_realized_r=avg_realized_r,
            max_drawdown_pct=max_drawdown_pct,
            average_holding_time_seconds=avg_hold,
            total_fees_paid=total_fees,
            total_slippage_cost=total_slippage,
            sharpe_ratio=sharpe,
            observation_start=obs_start,
            observation_end=obs_end,
            sample_size_sufficient=sample_sufficient,
            by_asset_class=by_asset,
            by_strategy=by_strat,
            by_symbol=by_sym,
            by_timeframe=by_tf,
            by_regime=by_reg,
            by_direction=by_dir,
            by_confidence_range=by_conf,
            data_quality_warnings=data_warnings,
            statistical_caveats=caveats,
        )
