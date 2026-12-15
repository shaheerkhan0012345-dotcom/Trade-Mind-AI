"""Phase 19.6: Unified Research Workflow, Qualification Policy, and Auditable Promotion."""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.core.persistence import (
    CURRENT_SCHEMA_VERSION,
    atomic_write_text,
    migrate_versioned_dict,
    safe_read_json,
)
from trademind.execution.backtest.analytics import (
    AdvancedPerformanceReport,
    PerformanceAnalyticsEngine,
    RiskMetricsReport,
)
from trademind.execution.backtest.historical import (
    BacktestRecord,
    DatasetCoverageReport,
    HistoricalBacktestConfig,
    HistoricalBacktestRunner,
    HistoricalDataEngine,
)
from trademind.execution.backtest.research import (
    MonteCarloReport,
    StrategyComparisonEntry,
    StrategyResearchEngine,
    run_monte_carlo,
)
from trademind.execution.backtest.walk_forward import (
    ParameterizedStrategyFactory,
    StageComparison,
    ValidationStatus,
    WalkForwardConfig,
    WalkForwardMode,
    WalkForwardValidationReport,
    WalkForwardValidator,
)


class QualificationPolicy(BaseModel):
    """Configurable gate preventing premature promotion of overfitted strategies."""

    min_sample_size: int = Field(default=15, ge=1)
    min_oos_profit_factor: float = Field(default=1.1, ge=0.0)
    max_drawdown_pct: float = Field(default=20.0, gt=0.0, le=100.0)
    max_cost_sensitivity_drop_pct: float = Field(default=50.0, ge=0.0, le=100.0)
    min_walk_forward_windows: int = Field(default=3, ge=1)
    require_zero_missing_gaps: bool = False
    disallow_unstable_params: bool = True


class QualificationDecision(BaseModel):
    """Research qualification result (never auto-promotes to production)."""

    qualified: bool
    status: str  # "RESEARCH_QUALIFIED_PENDING_PROMOTION" | "UNVERIFIED" | "DISQUALIFIED"
    reasons: list[str] = Field(default_factory=list)
    requires_explicit_promotion: bool = True


class PromotionRecord(BaseModel):
    """Explicit, auditable record of a human-approved strategy promotion."""

    promotion_id: str
    research_id: str
    strategy_id: str
    strategy_version: str
    approved_parameters: dict[str, Any]
    approved_by: str
    rationale: str
    approved_at: datetime
    note: str = "Auditable promotion record; live execution remains disabled by policy."


class UnifiedResearchReport(BaseModel):
    """Complete 14-step Phase 19.6 research report."""

    research_id: str
    created_at: datetime
    market: AssetClass
    instrument: str
    timeframe: Timeframe
    strategy_id: str
    strategy_version: str
    dataset_period: str
    dataset_quality: DatasetCoverageReport
    starting_capital: float
    execution_assumptions: dict[str, Any]
    fees_and_slippage: dict[str, Any]
    number_of_trades: int
    return_pct: float
    max_drawdown_pct: float
    profit_factor: float | None
    expectancy: float
    risk_metrics: RiskMetricsReport
    training_performance: StageComparison | None = None
    validation_performance: StageComparison | None = None
    out_of_sample_performance: StageComparison | None = None
    walk_forward_results: WalkForwardValidationReport
    robustness_findings: list[str] = Field(default_factory=list)
    monte_carlo: MonteCarloReport | None = None
    strategy_comparison: list[StrategyComparisonEntry] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    validation_classification: ValidationStatus
    qualification: QualificationDecision
    active_config_unchanged: bool = True
    steps_executed: list[str] = Field(default_factory=list)


class UnifiedResearchStore:
    """Persists UnifiedResearchReport and explicit PromotionRecord audit logs."""

    def __init__(self, store_dir: str | Path = "data/research") -> None:
        self._dir = Path(store_dir)

    def save_report(self, report: UnifiedResearchReport) -> Path:
        path = self._dir / f"{report.research_id}.json"
        payload = report.model_dump(mode="json")
        payload["schema_version"] = CURRENT_SCHEMA_VERSION
        atomic_write_text(path, json.dumps(payload, indent=2))
        return path

    def load_report(self, research_id: str) -> UnifiedResearchReport:
        path = self._dir / f"{research_id}.json"
        raw = safe_read_json(path)
        migrated = migrate_versioned_dict(raw)
        return UnifiedResearchReport.model_validate(migrated)

    def record_promotion(
        self,
        report: UnifiedResearchReport,
        *,
        approved_by: str,
        rationale: str,
    ) -> PromotionRecord:
        """Require explicit qualification + human rationale before recording promotion."""
        if not report.qualification.qualified:
            raise PermissionError(
                f"Cannot promote unverified/disqualified research {report.research_id}: "
                + "; ".join(report.qualification.reasons)
            )
        if not approved_by.strip() or not rationale.strip():
            raise ValueError("Explicit approved_by and rationale are required for promotion.")

        rec = PromotionRecord(
            promotion_id=f"PROMO-{uuid.uuid4().hex[:10].upper()}",
            research_id=report.research_id,
            strategy_id=report.strategy_id,
            strategy_version=report.strategy_version,
            approved_parameters=dict(report.walk_forward_results.windows[-1].selected_params)
            if report.walk_forward_results.windows
            else {},
            approved_by=approved_by.strip(),
            rationale=rationale.strip(),
            approved_at=datetime.now(tz=UTC),
        )
        promo_path = self._dir / "promotions.json"
        existing: list[dict[str, Any]] = []
        if promo_path.exists():
            existing = safe_read_json(promo_path)
        existing.append(rec.model_dump(mode="json"))
        atomic_write_text(promo_path, json.dumps(existing, indent=2))
        return rec


def evaluate_qualification(
    *,
    policy: QualificationPolicy,
    coverage: DatasetCoverageReport,
    analytics: AdvancedPerformanceReport,
    wf: WalkForwardValidationReport,
) -> QualificationDecision:
    """Evaluate whether research evidence meets configurable qualification policy."""
    reasons: list[str] = []
    oos_trades = wf.combined_oos_result.metrics.total_trades if wf.combined_oos_result else 0
    oos_pf = wf.combined_oos_result.metrics.profit_factor if wf.combined_oos_result else 0.0

    if oos_trades < policy.min_sample_size:
        reasons.append(
            f"OOS trade count ({oos_trades}) is below minimum ({policy.min_sample_size})."
        )
    if wf.window_count < policy.min_walk_forward_windows:
        reasons.append(
            f"Walk-forward windows ({wf.window_count}) < minimum "
            f"({policy.min_walk_forward_windows})."
        )
    if oos_pf < policy.min_oos_profit_factor:
        reasons.append(
            f"OOS profit factor ({oos_pf:.2f}) < minimum ({policy.min_oos_profit_factor:.2f})."
        )
    if analytics.risk.max_drawdown_pct > policy.max_drawdown_pct:
        reasons.append(
            f"Max drawdown ({analytics.risk.max_drawdown_pct:.2f}%) exceeds "
            f"{policy.max_drawdown_pct:.2f}%."
        )
    if wf.robustness is not None:
        drop = max(
            0.0,
            wf.robustness.baseline_oos_return_pct - wf.robustness.stressed_fees_oos_return_pct,
        )
        if drop > policy.max_cost_sensitivity_drop_pct:
            reasons.append(
                f"Cost-sensitivity return drop ({drop:.2f}%) exceeds "
                f"{policy.max_cost_sensitivity_drop_pct:.2f}%."
            )
    if policy.require_zero_missing_gaps and coverage.missing_candle_gaps > 0:
        reasons.append(f"Dataset has {coverage.missing_candle_gaps} missing candle gap(s).")
    if policy.disallow_unstable_params and wf.overfitting.unstable_parameter_selection:
        reasons.append("Parameter selection was unstable across walk-forward windows.")
    if wf.status in (ValidationStatus.INSUFFICIENT_DATA, ValidationStatus.FAILED_VALIDATION):
        reasons.append(f"Walk-forward status is {wf.status.value}.")

    if not reasons and wf.status == ValidationStatus.PASSED_CONFIGURED_VALIDATION:
        return QualificationDecision(
            qualified=True,
            status="RESEARCH_QUALIFIED_PENDING_PROMOTION",
            reasons=[
                "All configured qualification thresholds satisfied; awaiting manual promotion."
            ],
        )
    if wf.status == ValidationStatus.FAILED_VALIDATION:
        return QualificationDecision(qualified=False, status="DISQUALIFIED", reasons=reasons)
    return QualificationDecision(qualified=False, status="UNVERIFIED", reasons=reasons)


class UnifiedResearchWorkflow:
    """Executes the complete 14-step Phase 19 research, backtest, and validation workflow."""

    def __init__(
        self,
        *,
        data_engine: HistoricalDataEngine | None = None,
        runner: HistoricalBacktestRunner | None = None,
        analytics: PerformanceAnalyticsEngine | None = None,
        walk_forward: WalkForwardValidator | None = None,
        research_engine: StrategyResearchEngine | None = None,
        store: UnifiedResearchStore | None = None,
    ) -> None:
        self._data = data_engine or HistoricalDataEngine()
        self._runner = runner or HistoricalBacktestRunner(data_engine=self._data)
        self._analytics = analytics or PerformanceAnalyticsEngine()
        self._wf = walk_forward or WalkForwardValidator(data_engine=self._data, runner=self._runner)
        self._research = research_engine or StrategyResearchEngine(
            data_engine=self._data, runner=self._runner
        )
        self._store = store

    def run(
        self,
        *,
        raw_records: Sequence[OHLCVBar | dict[str, Any]],
        config: HistoricalBacktestConfig,
        wf_config: WalkForwardConfig | None = None,
        qualification_policy: QualificationPolicy | None = None,
        strategy_factory: ParameterizedStrategyFactory | None = None,
        custom_strategy: Any | None = None,
        comparison_candidates: list[tuple[str, HistoricalBacktestConfig, Any | None]] | None = None,
        persist: bool = False,
    ) -> UnifiedResearchReport:
        """Execute steps 1-14 without modifying active production strategy configurations."""
        steps = [
            "select_market_and_instrument",
            "select_timeframe",
            "select_historical_date_range",
            "validate_historical_dataset",
            "select_strategy",
            "configure_strategy_parameters",
        ]
        dataset = self._data.prepare_dataset(
            raw_records,
            symbol=config.symbol,
            asset_class=config.asset_class,
            timeframe=config.timeframe,
            provider="research_workflow",
            start_date=config.start_date,
            end_date=config.end_date,
        )

        steps.extend(["run_historical_backtest", "apply_fees_and_execution_costs"])
        cb = custom_strategy
        if cb is None and strategy_factory is not None:
            cb = strategy_factory(config.strategy_params)
        bt_record: BacktestRecord = self._runner.run(
            dataset, config, custom_strategy=cb, persist=False
        )

        steps.append("calculate_performance_metrics")
        perf_report: AdvancedPerformanceReport = self._analytics.analyze(
            bt_record, bars=dataset.bars
        )

        steps.extend(["run_chronological_validation", "run_walk_forward_testing"])
        n_bars = len(dataset.bars)
        wf_cfg = wf_config or WalkForwardConfig(
            mode=WalkForwardMode.ROLLING,
            train_bars=max(20, n_bars // 3),
            validation_bars=max(10, n_bars // 6),
            test_bars=max(10, n_bars // 6),
            parameter_grid=[config.strategy_params or {}],
            min_oos_trades_total=max(1, min(10, n_bars // 15)),
        )
        wf_base_cfg = config.model_copy(
            update={
                "min_warmup_bars": min(
                    config.min_warmup_bars,
                    max(10, min(wf_cfg.validation_bars, wf_cfg.test_bars) - 2),
                )
            }
        )
        wf_report = self._wf.evaluate(
            dataset, wf_base_cfg, wf_cfg, strategy_factory=strategy_factory, run_robustness=True
        )

        steps.append("run_robustness_analysis")
        mc = run_monte_carlo(
            bt_record.result.trades,
            initial_capital=config.initial_capital,
            simulations=150,
            seed=42,
        )
        robustness_findings: list[str] = list(wf_report.overfitting.reasons)
        if wf_report.robustness is not None:
            robustness_findings.append(
                f"2x-fee OOS return: {wf_report.robustness.stressed_fees_oos_return_pct:.2f}% "
                f"(baseline {wf_report.robustness.baseline_oos_return_pct:.2f}%)."
            )

        steps.append("compare_strategies")
        comp_entries: list[StrategyComparisonEntry] = []
        if comparison_candidates:
            comp_entries = self._research.compare_strategies(
                oos_bars=dataset.bars, candidates=comparison_candidates
            )

        steps.append("produce_research_report")
        policy = qualification_policy or QualificationPolicy()
        qual = evaluate_qualification(
            policy=policy,
            coverage=dataset.coverage,
            analytics=perf_report,
            wf=wf_report,
        )

        stage_map = {s.stage: s for s in wf_report.stage_comparisons}
        limitations = (
            list(dataset.coverage.warnings)
            + list(perf_report.caution.confidence_limitations)
            + [perf_report.caution.non_guarantee_disclaimer]
        )
        period = (
            f"{dataset.coverage.start_timestamp.isoformat()} -> "
            f"{dataset.coverage.end_timestamp.isoformat()}"
            if dataset.coverage.start_timestamp and dataset.coverage.end_timestamp
            else "empty"
        )

        res_id = f"RES-{uuid.uuid4().hex[:10].upper()}"
        report = UnifiedResearchReport(
            research_id=res_id,
            created_at=datetime.now(tz=UTC),
            market=config.asset_class,
            instrument=config.symbol,
            timeframe=config.timeframe,
            strategy_id=bt_record.strategy_name,
            strategy_version=bt_record.strategy_version,
            dataset_period=period,
            dataset_quality=dataset.coverage,
            starting_capital=config.initial_capital,
            execution_assumptions=bt_record.execution_assumptions,
            fees_and_slippage={
                "fee_bps_per_side": config.fee_bps_per_side,
                "slippage_bps_per_side": config.slippage_bps_per_side,
                "spread_bps": config.spread_bps,
            },
            number_of_trades=perf_report.core.total_trades,
            return_pct=perf_report.core.total_return_pct,
            max_drawdown_pct=perf_report.risk.max_drawdown_pct,
            profit_factor=perf_report.core.profit_factor,
            expectancy=perf_report.core.expectancy,
            risk_metrics=perf_report.risk,
            training_performance=stage_map.get("training"),
            validation_performance=stage_map.get("validation"),
            out_of_sample_performance=stage_map.get("out_of_sample"),
            walk_forward_results=wf_report,
            robustness_findings=robustness_findings,
            monte_carlo=mc,
            strategy_comparison=comp_entries,
            limitations=limitations,
            validation_classification=wf_report.status,
            qualification=qual,
            active_config_unchanged=True,
            steps_executed=steps,
        )
        if persist and self._store is not None:
            self._store.save_report(report)
        return report
