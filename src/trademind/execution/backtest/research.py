"""Phase 19.5: Strategy Optimization, Monte Carlo Resampling, and Robustness Research."""

from __future__ import annotations

import json
import random
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from itertools import product
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.models import OHLCVBar
from trademind.core.persistence import (
    CURRENT_SCHEMA_VERSION,
    atomic_write_text,
    migrate_versioned_dict,
    safe_read_json,
)
from trademind.execution.backtest.historical import (
    HistoricalBacktestConfig,
    HistoricalBacktestRunner,
    HistoricalDataEngine,
)
from trademind.execution.backtest.metrics import BacktestTrade, PerformanceMetrics
from trademind.execution.backtest.simulation import FeeSchedule, SlippageConfig
from trademind.execution.backtest.walk_forward import ParameterizedStrategyFactory
from trademind.intelligence.strategy.regime_intelligence import ADVANCED_STRATEGY_REGISTRY


class SearchMode(StrEnum):
    GRID = "grid"
    RANDOM = "random"


class ObjectiveKind(StrEnum):
    RISK_ADJUSTED_RETURN = "risk_adjusted_return"
    EXPECTANCY = "expectancy"
    PROFIT_FACTOR = "profit_factor"
    RETURN_WITH_DD_LIMIT = "return_with_dd_limit"


class ParameterBound(BaseModel):
    """Bounded discrete or stepped range for a single strategy parameter."""

    name: str
    values: list[float | int | str] = Field(default_factory=list)
    min_value: float | None = None
    max_value: float | None = None
    step: float | None = None

    def expand_values(self) -> list[float | int | str]:
        if self.values:
            return list(self.values)
        if self.min_value is None or self.max_value is None or not self.step or self.step <= 0:
            return []
        out: list[float | int | str] = []
        cur = self.min_value
        while cur <= self.max_value + 1e-9:
            out.append(round(cur, 6))
            cur += self.step
        return out


class OptimizationConfig(BaseModel):
    """Controlled optimization configuration with risk and sample-size guardrails."""

    search_mode: SearchMode = SearchMode.GRID
    objective: ObjectiveKind = ObjectiveKind.RISK_ADJUSTED_RETURN
    parameter_bounds: list[ParameterBound] = Field(default_factory=list)
    max_random_samples: int = Field(default=15, ge=1, le=200)
    seed: int = 42
    min_trades: int = Field(default=5, ge=1)
    max_drawdown_pct: float = Field(default=25.0, gt=0.0, le=100.0)


class CandidateEvaluation(BaseModel):
    """Evaluation result for one candidate parameter configuration."""

    params: dict[str, Any]
    train_score: float
    validation_score: float
    stability_score: float
    train_metrics: PerformanceMetrics
    validation_metrics: PerformanceMetrics
    rejected: bool = False
    rejection_reason: str | None = None


class MonteCarloReport(BaseModel):
    """Trade-sequence permutation sensitivity summary."""

    simulations: int
    seed: int
    trade_count: int
    median_return_pct: float
    p05_return_pct: float
    p95_return_pct: float
    median_max_drawdown_pct: float
    p95_max_drawdown_pct: float
    worst_simulated_drawdown_pct: float
    assumptions: list[str] = Field(default_factory=list)
    disclaimer: str = (
        "Trade-order resampling assumes independent trade outcomes; "
        "NOT a prediction of future market behavior."
    )


class MultipleTestingRecord(BaseModel):
    """Tracks search breadth to highlight selection-bias risk."""

    configurations_tested: int
    strategies_tested: int
    optimization_attempts: int
    selection_objective: ObjectiveKind
    data_periods_used: dict[str, str] = Field(default_factory=dict)
    final_selected_configuration: dict[str, Any] = Field(default_factory=dict)
    selection_bias_warning: str | None = None


class StrategyComparisonEntry(BaseModel):
    """Multi-dimensional comparison row for a candidate strategy/configuration."""

    label: str
    strategy_id: str
    params: dict[str, Any]
    oos_return_pct: float
    oos_max_drawdown_pct: float
    oos_expectancy: float
    oos_profit_factor: float
    oos_trade_count: int
    cost_sensitivity_drop_pct: float
    stability_score: float
    regime_suitability: str
    robustness_score: float
    qualified: bool
    disqualification_reason: str | None = None


class ResearchExperimentRecord(BaseModel):
    """Persisted Phase 19.5 research and optimization experiment."""

    experiment_id: str
    created_at: datetime
    strategy_id: str
    strategy_version: str
    parameter_configuration: dict[str, Any]
    dataset_id: str
    evaluation_windows: dict[str, str]
    optimization_objective: ObjectiveKind
    candidates: list[CandidateEvaluation] = Field(default_factory=list)
    oos_metrics: PerformanceMetrics | None = None
    oos_return_pct: float | None = None
    monte_carlo: MonteCarloReport | None = None
    multiple_testing: MultipleTestingRecord
    warnings: list[str] = Field(default_factory=list)
    selection_rationale: str


class ResearchStore:
    """Atomic, versioned JSON persistence for Phase 19.5 research experiments."""

    def __init__(self, store_dir: str | Path = "data/research") -> None:
        self._dir = Path(store_dir)

    def save(self, record: ResearchExperimentRecord) -> Path:
        path = self._dir / f"{record.experiment_id}.json"
        payload = record.model_dump(mode="json")
        payload["schema_version"] = CURRENT_SCHEMA_VERSION
        atomic_write_text(path, json.dumps(payload, indent=2))
        return path

    def load(self, experiment_id: str) -> ResearchExperimentRecord:
        path = self._dir / f"{experiment_id}.json"
        raw = safe_read_json(path)
        migrated = migrate_versioned_dict(raw)
        return ResearchExperimentRecord.model_validate(migrated)


def run_monte_carlo(
    trades: list[BacktestTrade],
    *,
    initial_capital: float,
    simulations: int = 200,
    seed: int = 42,
) -> MonteCarloReport:
    """Perform deterministic trade-sequence permutation resampling."""
    if not trades or initial_capital <= 0:
        return MonteCarloReport(
            simulations=0,
            seed=seed,
            trade_count=len(trades),
            median_return_pct=0.0,
            p05_return_pct=0.0,
            p95_return_pct=0.0,
            median_max_drawdown_pct=0.0,
            p95_max_drawdown_pct=0.0,
            worst_simulated_drawdown_pct=0.0,
            assumptions=["Insufficient trades for Monte Carlo resampling."],
        )

    rng = random.Random(seed)
    pnls = [t.net_pnl for t in trades]
    final_rets: list[float] = []
    max_dds: list[float] = []

    for _ in range(simulations):
        perm = list(pnls)
        rng.shuffle(perm)
        eq = initial_capital
        peak = eq
        max_dd = 0.0
        for p in perm:
            eq += p
            if eq > peak:
                peak = eq
            if peak > 0:
                dd = (peak - eq) / peak * 100.0
                max_dd = max(max_dd, dd)
        final_rets.append((eq - initial_capital) / initial_capital * 100.0)
        max_dds.append(max_dd)

    final_rets.sort()
    max_dds.sort()

    def _pct(arr: list[float], q: float) -> float:
        idx = min(len(arr) - 1, max(0, round(q * (len(arr) - 1))))
        return round(arr[idx], 4)

    return MonteCarloReport(
        simulations=simulations,
        seed=seed,
        trade_count=len(trades),
        median_return_pct=_pct(final_rets, 0.50),
        p05_return_pct=_pct(final_rets, 0.05),
        p95_return_pct=_pct(final_rets, 0.95),
        median_max_drawdown_pct=_pct(max_dds, 0.50),
        p95_max_drawdown_pct=_pct(max_dds, 0.95),
        worst_simulated_drawdown_pct=round(max_dds[-1], 4),
        assumptions=[
            f"Permuted {len(trades)} realized trade P&Ls across {simulations} iterations.",
            "Assumes trade outcomes are independent; ignores serial correlation and regime shifts.",
        ],
    )


def _score_objective(
    metrics: PerformanceMetrics,
    *,
    return_pct: float,
    objective: ObjectiveKind,
    min_trades: int,
    max_dd_pct: float,
) -> tuple[float, str | None]:
    if metrics.total_trades < min_trades:
        return -1e9, f"Trade count {metrics.total_trades} < min_trades {min_trades}."
    if metrics.max_drawdown_pct > max_dd_pct:
        return -1e9, f"Max drawdown {metrics.max_drawdown_pct:.2f}% > {max_dd_pct:.2f}%."

    if objective == ObjectiveKind.EXPECTANCY:
        return metrics.expectancy, None
    if objective == ObjectiveKind.PROFIT_FACTOR:
        return metrics.profit_factor, None
    if objective == ObjectiveKind.RETURN_WITH_DD_LIMIT:
        return return_pct - 0.5 * metrics.max_drawdown_pct, None
    # RISK_ADJUSTED_RETURN
    if metrics.sharpe_ratio != 0.0:
        return metrics.sharpe_ratio, None
    return return_pct / max(1.0, metrics.max_drawdown_pct), None


class StrategyResearchEngine:
    """Controlled optimizer, robustness researcher, and multi-strategy comparator."""

    def __init__(
        self,
        *,
        data_engine: HistoricalDataEngine | None = None,
        runner: HistoricalBacktestRunner | None = None,
        store: ResearchStore | None = None,
    ) -> None:
        self._data = data_engine or HistoricalDataEngine()
        self._runner = runner or HistoricalBacktestRunner(data_engine=self._data)
        self._store = store

    def _generate_candidates(
        self,
        opt_cfg: OptimizationConfig,
        constraint: Callable[[dict[str, Any]], bool] | None,
    ) -> list[dict[str, Any]]:
        if not opt_cfg.parameter_bounds:
            return [{}]
        names = [b.name for b in opt_cfg.parameter_bounds]
        value_lists = [b.expand_values() for b in opt_cfg.parameter_bounds]
        all_combos = [dict(zip(names, combo, strict=True)) for combo in product(*value_lists)]
        if constraint is not None:
            all_combos = [c for c in all_combos if constraint(c)]
        if (
            opt_cfg.search_mode == SearchMode.RANDOM
            and len(all_combos) > opt_cfg.max_random_samples
        ):
            rng = random.Random(opt_cfg.seed)
            return rng.sample(all_combos, opt_cfg.max_random_samples)
        return all_combos

    def optimize_and_research(
        self,
        *,
        train_bars: list[OHLCVBar],
        validation_bars: list[OHLCVBar],
        oos_bars: list[OHLCVBar] | None,
        base_config: HistoricalBacktestConfig,
        opt_config: OptimizationConfig,
        strategy_factory: ParameterizedStrategyFactory | None = None,
        constraint: Callable[[dict[str, Any]], bool] | None = None,
        persist: bool = False,
    ) -> ResearchExperimentRecord:
        """Optimize ONLY on train+validation, then evaluate frozen winner on optional OOS."""
        candidates_params = self._generate_candidates(opt_config, constraint)
        train_ds = self._data.prepare_dataset(
            train_bars,
            symbol=base_config.symbol,
            asset_class=base_config.asset_class,
            timeframe=base_config.timeframe,
            provider="research_train",
        )
        val_ds = self._data.prepare_dataset(
            validation_bars,
            symbol=base_config.symbol,
            asset_class=base_config.asset_class,
            timeframe=base_config.timeframe,
            provider="research_validation",
        )

        evals: list[CandidateEvaluation] = []
        for params in candidates_params:
            cfg = base_config.model_copy(update={"strategy_params": dict(params)})
            cb = strategy_factory(params) if strategy_factory is not None else None
            tr_rec = self._runner.run(train_ds, cfg, custom_strategy=cb, persist=False)
            val_rec = self._runner.run(val_ds, cfg, custom_strategy=cb, persist=False)

            tr_ret = (
                (tr_rec.result.final_equity - tr_rec.result.initial_capital)
                / tr_rec.result.initial_capital
                * 100.0
            )
            val_ret = (
                (val_rec.result.final_equity - val_rec.result.initial_capital)
                / val_rec.result.initial_capital
                * 100.0
            )

            tr_score, tr_rej = _score_objective(
                tr_rec.result.metrics,
                return_pct=tr_ret,
                objective=opt_config.objective,
                min_trades=opt_config.min_trades,
                max_dd_pct=opt_config.max_drawdown_pct,
            )
            val_score, val_rej = _score_objective(
                val_rec.result.metrics,
                return_pct=val_ret,
                objective=opt_config.objective,
                min_trades=max(1, opt_config.min_trades // 2),
                max_dd_pct=opt_config.max_drawdown_pct,
            )
            rejected = tr_rej is not None or val_rej is not None
            rej_reason = tr_rej or val_rej
            # Stability rewards consistent positive validation relative to train
            stab = 0.0
            if not rejected and tr_score > 0 and val_score > 0:
                stab = round(min(1.0, val_score / max(tr_score, 1e-6)), 4)

            evals.append(
                CandidateEvaluation(
                    params=params,
                    train_score=round(tr_score, 4),
                    validation_score=round(val_score, 4),
                    stability_score=stab,
                    train_metrics=tr_rec.result.metrics,
                    validation_metrics=val_rec.result.metrics,
                    rejected=rejected,
                    rejection_reason=rej_reason,
                )
            )

        valid_evals = [e for e in evals if not e.rejected]
        if valid_evals:
            # Prefer stable validation performance rather than raw train maximum
            best = max(
                valid_evals,
                key=lambda e: (e.validation_score * 0.6 + e.train_score * 0.4, e.stability_score),
            )
            selected_params = dict(best.params)
            rationale = (
                f"Selected {selected_params} via combined validation/train objective "
                f"({opt_config.objective.value}) with stability={best.stability_score:.2f}."
            )
        else:
            selected_params = dict(candidates_params[0]) if candidates_params else {}
            rationale = (
                "No candidate satisfied min_trades and max_drawdown_pct constraints; "
                "defaulted to first configuration with warning."
            )

        oos_metrics: PerformanceMetrics | None = None
        oos_ret: float | None = None
        mc_report: MonteCarloReport | None = None
        if oos_bars and valid_evals:
            oos_ds = self._data.prepare_dataset(
                oos_bars,
                symbol=base_config.symbol,
                asset_class=base_config.asset_class,
                timeframe=base_config.timeframe,
                provider="research_oos",
            )
            oos_cfg = base_config.model_copy(update={"strategy_params": selected_params})
            oos_cb = strategy_factory(selected_params) if strategy_factory is not None else None
            oos_rec = self._runner.run(oos_ds, oos_cfg, custom_strategy=oos_cb, persist=False)
            oos_metrics = oos_rec.result.metrics
            oos_ret = round(
                (oos_rec.result.final_equity - oos_rec.result.initial_capital)
                / oos_rec.result.initial_capital
                * 100.0,
                4,
            )
            mc_report = run_monte_carlo(
                oos_rec.result.trades,
                initial_capital=base_config.initial_capital,
                seed=opt_config.seed,
            )

        warnings: list[str] = []
        bias_warn: str | None = None
        if len(candidates_params) > 20:
            bias_warn = (
                f"Tested {len(candidates_params)} configurations; high multiple-testing "
                "selection-bias risk."
            )
            warnings.append(bias_warn)
        if not valid_evals:
            warnings.append("All parameter candidates were rejected by risk/trade-count filters.")

        strat_ver = (
            ADVANCED_STRATEGY_REGISTRY[base_config.strategy_id].version
            if base_config.strategy_id in ADVANCED_STRATEGY_REGISTRY
            else "custom-1.0.0"
        )
        mt = MultipleTestingRecord(
            configurations_tested=len(candidates_params),
            strategies_tested=1,
            optimization_attempts=len(candidates_params),
            selection_objective=opt_config.objective,
            data_periods_used={
                "train": (
                    f"{train_bars[0].timestamp.isoformat()}->{train_bars[-1].timestamp.isoformat()}"
                ),
                "validation": (
                    f"{validation_bars[0].timestamp.isoformat()}->"
                    f"{validation_bars[-1].timestamp.isoformat()}"
                ),
            },
            final_selected_configuration=selected_params,
            selection_bias_warning=bias_warn,
        )

        exp_id = f"EXP-{uuid.uuid4().hex[:10].upper()}"
        rec = ResearchExperimentRecord(
            experiment_id=exp_id,
            created_at=datetime.now(tz=UTC),
            strategy_id=base_config.strategy_id,
            strategy_version=strat_ver,
            parameter_configuration=selected_params,
            dataset_id=train_ds.coverage.dataset_id,
            evaluation_windows=mt.data_periods_used,
            optimization_objective=opt_config.objective,
            candidates=evals,
            oos_metrics=oos_metrics,
            oos_return_pct=oos_ret,
            monte_carlo=mc_report,
            multiple_testing=mt,
            warnings=warnings,
            selection_rationale=rationale,
        )
        if persist and self._store is not None:
            self._store.save(rec)
        return rec

    def compare_strategies(
        self,
        *,
        oos_bars: list[OHLCVBar],
        candidates: list[tuple[str, HistoricalBacktestConfig, Any | None]],
        min_trades: int = 5,
        max_drawdown_pct: float = 25.0,
    ) -> list[StrategyComparisonEntry]:
        """Compare multiple strategies on OOS data using robustness, not raw return alone."""
        entries: list[StrategyComparisonEntry] = []
        for label, cfg, cb in candidates:
            ds = self._data.prepare_dataset(
                oos_bars,
                symbol=cfg.symbol,
                asset_class=cfg.asset_class,
                timeframe=cfg.timeframe,
                provider="comparison_oos",
            )
            base_rec = self._runner.run(ds, cfg, custom_strategy=cb, persist=False)
            base_ret = (
                (base_rec.result.final_equity - base_rec.result.initial_capital)
                / base_rec.result.initial_capital
                * 100.0
            )
            m = base_rec.result.metrics

            # Stressed 2x fee/slippage sensitivity check
            stress_cfg = cfg.model_copy(
                update={
                    "fee_schedule": FeeSchedule(
                        maker_fee_bps=cfg.fee_bps_per_side * 2.0,
                        taker_fee_bps=cfg.fee_bps_per_side * 2.0,
                    ),
                    "slippage_config": SlippageConfig(
                        fixed_slippage_bps=cfg.slippage_bps_per_side * 2.0,
                        spread_bps=cfg.spread_bps * 2.0,
                    ),
                }
            )
            stress_rec = self._runner.run(ds, stress_cfg, custom_strategy=cb, persist=False)
            stress_ret = (
                (stress_rec.result.final_equity - stress_rec.result.initial_capital)
                / stress_rec.result.initial_capital
                * 100.0
            )
            cost_drop = round(max(0.0, base_ret - stress_ret), 4)

            disq: str | None = None
            if m.total_trades < min_trades:
                disq = f"Insufficient OOS trades ({m.total_trades} < {min_trades})."
            elif m.max_drawdown_pct > max_drawdown_pct:
                disq = f"OOS max drawdown {m.max_drawdown_pct:.2f}% > {max_drawdown_pct:.2f}%."

            stability = round(max(0.0, 1.0 - (cost_drop / max(abs(base_ret), 1.0))), 4)
            # Robustness score penalizes drawdown and cost fragility
            rob_score = (
                round(
                    (m.profit_factor * 0.4)
                    + (stability * 0.4)
                    - (m.max_drawdown_pct * 0.05)
                    + (min(m.sharpe_ratio, 3.0) * 0.2),
                    4,
                )
                if disq is None
                else -999.0
            )
            reg_info = (
                ", ".join(
                    r.value for r in ADVANCED_STRATEGY_REGISTRY[cfg.strategy_id].suitable_regimes
                )
                if cfg.strategy_id in ADVANCED_STRATEGY_REGISTRY
                else "custom_defined"
            )

            entries.append(
                StrategyComparisonEntry(
                    label=label,
                    strategy_id=cfg.strategy_id,
                    params=cfg.strategy_params,
                    oos_return_pct=round(base_ret, 4),
                    oos_max_drawdown_pct=m.max_drawdown_pct,
                    oos_expectancy=m.expectancy,
                    oos_profit_factor=m.profit_factor,
                    oos_trade_count=m.total_trades,
                    cost_sensitivity_drop_pct=cost_drop,
                    stability_score=stability,
                    regime_suitability=reg_info,
                    robustness_score=rob_score,
                    qualified=disq is None,
                    disqualification_reason=disq,
                )
            )

        return sorted(entries, key=lambda e: e.robustness_score, reverse=True)
