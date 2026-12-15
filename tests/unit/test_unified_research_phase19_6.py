"""Unit tests for Phase 19.6: Unified Research Engine and Final Validation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from trademind.core.config import ExecutionSettings
from trademind.core.models import AssetClass, OHLCVBar, OrderSide, Timeframe
from trademind.execution.backtest import (
    BacktestOrderIntent,
    HistoricalBacktestConfig,
    QualificationPolicy,
    UnifiedResearchStore,
    UnifiedResearchWorkflow,
    ValidationStatus,
    WalkForwardConfig,
    WalkForwardMode,
)
from trademind.intelligence.skill_interface import SkillEngineInterface


def _uptrend_bars(
    n: int = 160,
    *,
    symbol: str = "BTCUSDT",
    timeframe: Timeframe = Timeframe.H1,
) -> list[OHLCVBar]:
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    step = timedelta(days=1) if timeframe == Timeframe.D1 else timedelta(hours=1)
    bars: list[OHLCVBar] = []
    px = 100.0
    for i in range(n):
        o = px
        px += 0.5
        bars.append(
            OHLCVBar(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=t0 + step * i,
                open=round(o, 4),
                high=round(px + 0.4, 4),
                low=round(o - 0.3, 4),
                close=round(px, 4),
                volume=1200.0,
            )
        )
    return bars


def test_unified_14_step_research_qualification_and_auditable_promotion(tmp_path: Path) -> None:
    store = UnifiedResearchStore(tmp_path / "research")
    wf = UnifiedResearchWorkflow(store=store)
    bars = _uptrend_bars(160)

    def factory(params: dict[str, Any]):  # type: ignore[no-untyped-def]
        tp = float(params.get("tp", 2.0))

        def strat(history: list[OHLCVBar]) -> BacktestOrderIntent | None:
            if len(history) % 3 == 0:
                c = history[-1].close
                return BacktestOrderIntent(
                    side=OrderSide.BUY, quantity=10.0, stop_loss=c - 1.5, take_profit=c + tp
                )
            return None

        return strat

    cfg = HistoricalBacktestConfig(
        initial_capital=10_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="custom_callback",
        strategy_params={"tp": 2.0},
        min_warmup_bars=10,
        fee_bps_per_side=0.0,
        slippage_bps_per_side=0.0,
        spread_bps=0.0,
    )
    wf_cfg = WalkForwardConfig(
        mode=WalkForwardMode.ROLLING,
        train_bars=40,
        validation_bars=20,
        test_bars=20,
        step_bars=20,
        parameter_grid=[{"tp": 1.0}, {"tp": 2.0}],
        min_oos_trades_total=6,
        min_oos_profit_factor=1.1,
    )
    policy = QualificationPolicy(
        min_sample_size=6,
        min_oos_profit_factor=1.1,
        max_drawdown_pct=20.0,
        min_walk_forward_windows=3,
    )

    report = wf.run(
        raw_records=bars,
        config=cfg,
        wf_config=wf_cfg,
        qualification_policy=policy,
        strategy_factory=factory,
        persist=True,
    )
    assert len(report.steps_executed) == 14
    assert report.validation_classification == ValidationStatus.PASSED_CONFIGURED_VALIDATION
    assert report.qualification.qualified is True
    assert report.qualification.status == "RESEARCH_QUALIFIED_PENDING_PROMOTION"
    assert report.active_config_unchanged is True
    assert report.monte_carlo is not None

    loaded = store.load_report(report.research_id)
    assert loaded.research_id == report.research_id

    # Explicit auditable promotion
    promo = store.record_promotion(
        report,
        approved_by="quant_reviewer",
        rationale="Passed 5-window OOS walk-forward and cost stress checks.",
    )
    assert promo.research_id == report.research_id
    assert (tmp_path / "research" / "promotions.json").is_file()

    # Unqualified report cannot be promoted
    strict_policy = QualificationPolicy(min_sample_size=1000)
    unverified_rep = wf.run(
        raw_records=bars,
        config=cfg,
        wf_config=wf_cfg,
        qualification_policy=strict_policy,
        strategy_factory=factory,
    )
    assert unverified_rep.qualification.qualified is False
    assert unverified_rep.qualification.status == "UNVERIFIED"
    with pytest.raises(PermissionError):
        store.record_promotion(
            unverified_rep, approved_by="quant_reviewer", rationale="Should fail"
        )


def test_conversational_research_tools_and_safety_defaults(tmp_path: Path) -> None:
    skill = SkillEngineInterface(state_dir=tmp_path)
    eq_bars = _uptrend_bars(240, symbol="AAPL", timeframe=Timeframe.D1)

    res = skill.dispatch(
        "run_strategy_research",
        symbol="AAPL",
        market="equity",
        timeframe="1d",
        strategy_id="trend_following",
        bars=eq_bars,
    )
    assert res.success is True
    assert res.result["instrument"] == "AAPL"
    assert res.result["active_config_unchanged"] is True

    cmp_res = skill.dispatch(
        "compare_backtest_strategies",
        symbol="AAPL",
        market="equity",
        timeframe="1d",
        strategy_ids=["trend_following", "momentum_continuation"],
        bars=eq_bars,
    )
    assert cmp_res.success is True
    assert cmp_res.result["count"] == 2

    # Final safety verification
    exec_cfg = ExecutionSettings()
    assert exec_cfg.mode == "paper"
    assert exec_cfg.live_trading_enabled is False
