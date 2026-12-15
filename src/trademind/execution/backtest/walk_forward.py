"""Phase 19.4: Walk-Forward Testing, Out-of-Sample Validation, and Overfitting Detection."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from trademind.core.exceptions import ExecutionError
from trademind.core.models import OHLCVBar
from trademind.execution.backtest.engine import BacktestOrderIntent
from trademind.execution.backtest.historical import (
    HistoricalBacktestConfig,
    HistoricalBacktestRunner,
    HistoricalDataEngine,
    HistoricalDataset,
)
from trademind.execution.backtest.metrics import (
    BacktestResult,
    BacktestTrade,
    PerformanceMetrics,
    compute_performance_metrics,
)
from trademind.execution.backtest.simulation import (
    FeeSchedule,
    SimulatedOrderIntent,
    SlippageConfig,
)


class WalkForwardMode(StrEnum):
    ROLLING = "rolling"
    EXPANDING = "expanding"


class ValidationStatus(StrEnum):
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    FAILED_VALIDATION = "FAILED_VALIDATION"
    WEAK_GENERALIZATION = "WEAK_GENERALIZATION"
    PROMISING_BUT_UNVERIFIED = "PROMISING_BUT_UNVERIFIED"
    PASSED_CONFIGURED_VALIDATION = "PASSED_CONFIGURED_VALIDATION"


def _default_parameter_grid() -> list[dict[str, Any]]:
    return [{}]


class WalkForwardConfig(BaseModel):
    """Configuration for chronological train/validation/test walk-forward evaluation."""

    mode: WalkForwardMode = WalkForwardMode.ROLLING
    train_bars: int = Field(ge=20)
    validation_bars: int = Field(ge=10)
    test_bars: int = Field(ge=10)
    step_bars: int | None = Field(default=None, ge=1)
    parameter_grid: list[dict[str, Any]] = Field(default_factory=_default_parameter_grid)
    min_oos_trades_total: int = Field(default=10, ge=1)
    min_oos_profit_factor: float = Field(default=1.05, ge=0.0)
    max_train_to_oos_deterioration_pct: float = Field(default=50.0, ge=0.0, le=100.0)

    @model_validator(mode="after")
    def _validate_grid(self) -> WalkForwardConfig:
        if not self.parameter_grid:
            raise ValueError("parameter_grid must contain at least one parameter dict.")
        return self


class SplitSummary(BaseModel):
    """Performance summary for a single isolated chronological slice."""

    start_timestamp: datetime
    end_timestamp: datetime
    bar_count: int
    return_pct: float
    metrics: PerformanceMetrics


class WalkForwardWindowResult(BaseModel):
    """Complete isolated result for one walk-forward window."""

    window_index: int
    selected_params: dict[str, Any]
    train: SplitSummary
    validation: SplitSummary
    out_of_sample: SplitSummary
    oos_trades: list[BacktestTrade] = Field(default_factory=list)


class StageComparison(BaseModel):
    """Comparison across training, validation, and combined out-of-sample stages."""

    stage: str
    avg_return_pct: float
    avg_max_drawdown_pct: float
    avg_profit_factor: float
    avg_expectancy: float
    avg_win_rate: float
    avg_trade_frequency_per_100_bars: float
    avg_sharpe_ratio: float


class OverfittingFlags(BaseModel):
    """Objective overfitting and fragility diagnostics."""

    large_train_to_test_deterioration: bool = False
    unstable_parameter_selection: bool = False
    very_low_trade_count: bool = False
    excessive_parameter_sensitivity: bool = False
    narrow_period_dependency: bool = False
    reasons: list[str] = Field(default_factory=list)


class RobustnessReport(BaseModel):
    """Sensitivity checks under higher fees, higher slippage, and parameter changes."""

    baseline_oos_return_pct: float
    stressed_fees_oos_return_pct: float
    stressed_slippage_oos_return_pct: float
    parameter_variants_returns_pct: list[float] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class WalkForwardValidationReport(BaseModel):
    """Complete Phase 19.4 walk-forward validation report."""

    status: ValidationStatus
    status_disclaimer: str = (
        "Research validation status only; NOT a promise or guarantee of future profitability."
    )
    mode: WalkForwardMode
    window_count: int
    windows: list[WalkForwardWindowResult] = Field(default_factory=list)
    combined_oos_result: BacktestResult | None = None
    stage_comparisons: list[StageComparison] = Field(default_factory=list)
    overfitting: OverfittingFlags
    robustness: RobustnessReport | None = None
    summary_notes: list[str] = Field(default_factory=list)


ParameterizedStrategyFactory = Callable[
    [dict[str, Any]],
    Callable[[list[OHLCVBar]], BacktestOrderIntent | SimulatedOrderIntent | None],
]


class WalkForwardValidator:
    """Chronological rolling/expanding walk-forward validator with strict isolation."""

    def __init__(
        self,
        *,
        data_engine: HistoricalDataEngine | None = None,
        runner: HistoricalBacktestRunner | None = None,
    ) -> None:
        self._data = data_engine or HistoricalDataEngine()
        self._runner = runner or HistoricalBacktestRunner(data_engine=self._data)

    def _run_slice(
        self,
        bars: list[OHLCVBar],
        base_config: HistoricalBacktestConfig,
        params: dict[str, Any],
        strategy_factory: ParameterizedStrategyFactory | None,
    ) -> tuple[SplitSummary, BacktestResult]:
        # Re-normalize slice independently to prevent cross-window leakage
        ds = self._data.prepare_dataset(
            bars,
            symbol=base_config.symbol,
            asset_class=base_config.asset_class,
            timeframe=base_config.timeframe,
            provider="walk_forward_slice",
        )
        cfg = base_config.model_copy(update={"strategy_params": dict(params)})
        cb = strategy_factory(params) if strategy_factory is not None else None
        rec = self._runner.run(ds, cfg, custom_strategy=cb, persist=False)
        ret_pct = (
            (rec.result.final_equity - rec.result.initial_capital)
            / rec.result.initial_capital
            * 100.0
        )
        summary = SplitSummary(
            start_timestamp=bars[0].timestamp,
            end_timestamp=bars[-1].timestamp,
            bar_count=len(bars),
            return_pct=round(ret_pct, 4),
            metrics=rec.result.metrics,
        )
        return summary, rec.result

    def evaluate(
        self,
        dataset: HistoricalDataset,
        base_config: HistoricalBacktestConfig,
        wf_config: WalkForwardConfig,
        *,
        strategy_factory: ParameterizedStrategyFactory | None = None,
        run_robustness: bool = True,
    ) -> WalkForwardValidationReport:
        """Execute chronological train -> validate -> OOS walk-forward evaluation."""
        bars = sorted(dataset.bars, key=lambda b: b.timestamp)
        step = wf_config.step_bars or wf_config.test_bars
        min_needed = wf_config.train_bars + wf_config.validation_bars + wf_config.test_bars

        if len(bars) < min_needed:
            return WalkForwardValidationReport(
                status=ValidationStatus.INSUFFICIENT_DATA,
                mode=wf_config.mode,
                window_count=0,
                overfitting=OverfittingFlags(
                    very_low_trade_count=True,
                    reasons=[
                        f"Need at least {min_needed} bars for 1 walk-forward window; "
                        f"got {len(bars)}."
                    ],
                ),
                summary_notes=["Insufficient historical data for walk-forward evaluation."],
            )

        windows: list[WalkForwardWindowResult] = []
        oos_all_trades: list[BacktestTrade] = []
        oos_equity_curve: list[float] = [base_config.initial_capital]
        cur_equity = base_config.initial_capital

        anchor = 0
        w_idx = 0
        while True:
            train_start = 0 if wf_config.mode == WalkForwardMode.EXPANDING else anchor
            train_end = anchor + wf_config.train_bars
            val_end = train_end + wf_config.validation_bars
            test_end = val_end + wf_config.test_bars
            if test_end > len(bars):
                break

            train_bars = bars[train_start:train_end]
            val_bars = bars[train_end:val_end]
            test_bars = bars[val_end:test_end]

            # Strict temporal boundary assertion
            if not (
                train_bars[-1].timestamp < val_bars[0].timestamp
                and val_bars[-1].timestamp < test_bars[0].timestamp
            ):
                raise ExecutionError("Walk-forward slices must be strictly chronological.")

            # Step 2: Select best params using TRAINING data ONLY
            best_params = wf_config.parameter_grid[0]
            best_train_summary: SplitSummary | None = None
            best_score = float("-inf")
            for cand_params in wf_config.parameter_grid:
                tr_sum, _ = self._run_slice(train_bars, base_config, cand_params, strategy_factory)
                score = tr_sum.metrics.net_profit
                if score > best_score:
                    best_score = score
                    best_params = dict(cand_params)
                    best_train_summary = tr_sum

            assert best_train_summary is not None

            # Step 3: Validate frozen params on VALIDATION slice
            val_sum, _ = self._run_slice(val_bars, base_config, best_params, strategy_factory)

            # Step 4 & 5: Freeze selected params and evaluate on unseen OOS TEST slice
            oos_sum, oos_res = self._run_slice(
                test_bars, base_config, best_params, strategy_factory
            )

            windows.append(
                WalkForwardWindowResult(
                    window_index=w_idx,
                    selected_params=best_params,
                    train=best_train_summary,
                    validation=val_sum,
                    out_of_sample=oos_sum,
                    oos_trades=list(oos_res.trades),
                )
            )
            oos_all_trades.extend(oos_res.trades)
            for t in oos_res.trades:
                cur_equity += t.net_pnl
                oos_equity_curve.append(round(cur_equity, 2))

            anchor += step
            w_idx += 1

        if not windows:
            return WalkForwardValidationReport(
                status=ValidationStatus.INSUFFICIENT_DATA,
                mode=wf_config.mode,
                window_count=0,
                overfitting=OverfittingFlags(
                    very_low_trade_count=True,
                    reasons=["No complete walk-forward windows could be constructed."],
                ),
            )

        total_oos_bars = sum(w.out_of_sample.bar_count for w in windows)
        oos_metrics = compute_performance_metrics(
            oos_all_trades,
            oos_equity_curve,
            bars_processed=total_oos_bars,
            periods_per_year=base_config.periods_per_year,
        )
        combined_oos = BacktestResult(
            simulated=True,
            initial_capital=base_config.initial_capital,
            final_equity=round(cur_equity, 2),
            bars_processed=total_oos_bars,
            trades=oos_all_trades,
            equity_curve=oos_equity_curve,
            metrics=oos_metrics,
            notes=["Combined unseen out-of-sample walk-forward test windows."],
        )

        def _stage_comp(name: str, items: list[SplitSummary]) -> StageComparison:
            n = len(items)
            return StageComparison(
                stage=name,
                avg_return_pct=round(sum(x.return_pct for x in items) / n, 4),
                avg_max_drawdown_pct=round(sum(x.metrics.max_drawdown_pct for x in items) / n, 4),
                avg_profit_factor=round(sum(x.metrics.profit_factor for x in items) / n, 4),
                avg_expectancy=round(sum(x.metrics.expectancy for x in items) / n, 2),
                avg_win_rate=round(sum(x.metrics.win_rate for x in items) / n, 2),
                avg_trade_frequency_per_100_bars=round(
                    sum(x.metrics.trade_frequency_per_100_bars for x in items) / n, 2
                ),
                avg_sharpe_ratio=round(sum(x.metrics.sharpe_ratio for x in items) / n, 4),
            )

        tr_comp = _stage_comp("training", [w.train for w in windows])
        val_comp = _stage_comp("validation", [w.validation for w in windows])
        oos_comp = _stage_comp("out_of_sample", [w.out_of_sample for w in windows])

        # Overfitting detection (compare per-bar return rates so unequal slice lengths are fair)
        reasons: list[str] = []
        deterioration = False
        avg_train_rate = sum(w.train.return_pct / max(1, w.train.bar_count) for w in windows) / len(
            windows
        )
        avg_oos_rate = sum(
            w.out_of_sample.return_pct / max(1, w.out_of_sample.bar_count) for w in windows
        ) / len(windows)
        if avg_train_rate > 0:
            drop_pct = (avg_train_rate - avg_oos_rate) / avg_train_rate * 100.0
            if drop_pct > wf_config.max_train_to_oos_deterioration_pct:
                deterioration = True
                reasons.append(
                    f"Train-to-OOS per-bar return deteriorated by {drop_pct:.1f}% "
                    f"(train={tr_comp.avg_return_pct:.2f}%, oos={oos_comp.avg_return_pct:.2f}%)."
                )

        distinct_params = {str(sorted(w.selected_params.items())) for w in windows}
        unstable = len(wf_config.parameter_grid) > 1 and len(distinct_params) > max(
            1, len(windows) // 2
        )
        if unstable:
            reasons.append(
                f"Unstable parameter selection across {len(windows)} windows "
                f"({len(distinct_params)} distinct sets)."
            )

        low_trades = len(oos_all_trades) < wf_config.min_oos_trades_total
        if low_trades:
            reasons.append(
                f"Very low OOS trade count ({len(oos_all_trades)} < "
                f"{wf_config.min_oos_trades_total})."
            )

        narrow_dep = False
        total_oos_net = sum(t.net_pnl for t in oos_all_trades)
        if total_oos_net > 0 and len(windows) >= 2:
            max_win_pnl = max(sum(t.net_pnl for t in w.oos_trades) for w in windows)
            if max_win_pnl / total_oos_net > 0.75:
                narrow_dep = True
                reasons.append("Over 75% of OOS net profit comes from a single test window.")

        robustness: RobustnessReport | None = None
        param_sens = False
        if run_robustness:
            robustness, param_sens = self._run_robustness(
                windows=windows,
                bars=bars,
                base_config=base_config,
                wf_config=wf_config,
                baseline_oos_ret=oos_comp.avg_return_pct,
                strategy_factory=strategy_factory,
            )
            if param_sens:
                reasons.append("Excessive parameter sensitivity across grid variants.")

        flags = OverfittingFlags(
            large_train_to_test_deterioration=deterioration,
            unstable_parameter_selection=unstable,
            very_low_trade_count=low_trades,
            excessive_parameter_sensitivity=param_sens,
            narrow_period_dependency=narrow_dep,
            reasons=reasons,
        )

        # Classification
        if len(windows) < 2 or low_trades:
            status = (
                ValidationStatus.PROMISING_BUT_UNVERIFIED
                if oos_metrics.net_profit > 0
                else ValidationStatus.INSUFFICIENT_DATA
            )
        elif oos_metrics.net_profit <= 0 or oos_metrics.profit_factor < 1.0:
            status = ValidationStatus.FAILED_VALIDATION
        elif deterioration or unstable or narrow_dep or param_sens:
            status = ValidationStatus.WEAK_GENERALIZATION
        elif oos_metrics.profit_factor >= wf_config.min_oos_profit_factor:
            status = ValidationStatus.PASSED_CONFIGURED_VALIDATION
        else:
            status = ValidationStatus.PROMISING_BUT_UNVERIFIED

        return WalkForwardValidationReport(
            status=status,
            mode=wf_config.mode,
            window_count=len(windows),
            windows=windows,
            combined_oos_result=combined_oos,
            stage_comparisons=[tr_comp, val_comp, oos_comp],
            overfitting=flags,
            robustness=robustness,
            summary_notes=[
                "Correlated instruments or overlapping windows are not independent evidence.",
                f"Validation completed across {len(windows)} chronological OOS window(s).",
            ],
        )

    def _run_robustness(
        self,
        *,
        windows: list[WalkForwardWindowResult],
        bars: list[OHLCVBar],
        base_config: HistoricalBacktestConfig,
        wf_config: WalkForwardConfig,
        baseline_oos_ret: float,
        strategy_factory: ParameterizedStrategyFactory | None,
    ) -> tuple[RobustnessReport, bool]:
        # Evaluate first OOS slice under 2x fees and 2x slippage + parameter grid variants
        w0 = windows[0]
        oos_bars = [
            b
            for b in bars
            if w0.out_of_sample.start_timestamp <= b.timestamp <= w0.out_of_sample.end_timestamp
        ]
        fee_cfg = base_config.model_copy(
            update={
                "fee_schedule": FeeSchedule(
                    maker_fee_bps=base_config.fee_bps_per_side * 2.0,
                    taker_fee_bps=base_config.fee_bps_per_side * 2.0,
                )
            }
        )
        slip_cfg = base_config.model_copy(
            update={
                "slippage_config": SlippageConfig(
                    fixed_slippage_bps=base_config.slippage_bps_per_side * 2.0,
                    spread_bps=base_config.spread_bps * 2.0,
                )
            }
        )
        fee_sum, _ = self._run_slice(oos_bars, fee_cfg, w0.selected_params, strategy_factory)
        slip_sum, _ = self._run_slice(oos_bars, slip_cfg, w0.selected_params, strategy_factory)

        variant_rets: list[float] = []
        for p in wf_config.parameter_grid[:5]:
            v_sum, _ = self._run_slice(oos_bars, base_config, p, strategy_factory)
            variant_rets.append(v_sum.return_pct)

        excessive_sens = False
        if len(variant_rets) >= 2:
            spread_ret = max(variant_rets) - min(variant_rets)
            if spread_ret > 25.0 and min(variant_rets) < 0 < max(variant_rets):
                excessive_sens = True

        rep = RobustnessReport(
            baseline_oos_return_pct=baseline_oos_ret,
            stressed_fees_oos_return_pct=fee_sum.return_pct,
            stressed_slippage_oos_return_pct=slip_sum.return_pct,
            parameter_variants_returns_pct=variant_rets,
            notes=[
                "Stress tests applied 2x fees and 2x slippage/spread on the first OOS window.",
            ],
        )
        return rep, excessive_sens
