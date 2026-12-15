"""Unit tests for Phase 19.5: Strategy Optimization and Robustness Research."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from trademind.core.models import AssetClass, OHLCVBar, OrderSide, Timeframe
from trademind.execution.backtest import (
    BacktestOrderIntent,
    BacktestTrade,
    HistoricalBacktestConfig,
    ObjectiveKind,
    OptimizationConfig,
    ParameterBound,
    ResearchStore,
    SearchMode,
    StrategyResearchEngine,
    run_monte_carlo,
)


def _bars(n: int = 150, *, step: float = 0.5) -> list[OHLCVBar]:
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    bars: list[OHLCVBar] = []
    px = 100.0
    for i in range(n):
        o = px
        px += step
        bars.append(
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=Timeframe.H1,
                timestamp=t0 + timedelta(hours=i),
                open=round(o, 4),
                high=round(px + 0.4, 4),
                low=round(o - 0.3, 4),
                close=round(px, 4),
                volume=1000.0,
            )
        )
    return bars


def test_grid_random_optimization_train_oos_isolation_and_persistence(tmp_path: Path) -> None:
    store = ResearchStore(tmp_path / "research")
    research = StrategyResearchEngine(store=store)
    bars = _bars(150)
    train_bars, val_bars, oos_bars = bars[:60], bars[60:105], bars[105:]

    def factory(params: dict[str, Any]):  # type: ignore[no-untyped-def]
        tp = float(params.get("tp", 2.0))
        sl = float(params.get("sl", 1.0))

        def strat(history: list[OHLCVBar]) -> BacktestOrderIntent | None:
            if len(history) % 3 == 0:
                c = history[-1].close
                return BacktestOrderIntent(
                    side=OrderSide.BUY, quantity=10.0, stop_loss=c - sl, take_profit=c + tp
                )
            return None

        return strat

    base_cfg = HistoricalBacktestConfig(
        initial_capital=10_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="custom_callback",
        min_warmup_bars=10,
        fee_bps_per_side=0.0,
        slippage_bps_per_side=0.0,
        spread_bps=0.0,
    )
    opt_cfg = OptimizationConfig(
        search_mode=SearchMode.GRID,
        objective=ObjectiveKind.RISK_ADJUSTED_RETURN,
        parameter_bounds=[
            ParameterBound(name="tp", values=[1.0, 2.0, 3.0]),
            ParameterBound(name="sl", values=[1.0, 2.0]),
        ],
        min_trades=4,
        max_drawdown_pct=20.0,
    )

    # Constraint enforces tp > sl
    rec = research.optimize_and_research(
        train_bars=train_bars,
        validation_bars=val_bars,
        oos_bars=oos_bars,
        base_config=base_cfg,
        opt_config=opt_cfg,
        strategy_factory=factory,
        constraint=lambda p: float(p["tp"]) > float(p["sl"]),
        persist=True,
    )
    # 3*2 = 6 combos, minus those with tp <= sl -> 3 valid combos
    assert rec.multiple_testing.configurations_tested == 3
    assert rec.parameter_configuration["tp"] > rec.parameter_configuration["sl"]
    assert rec.oos_metrics is not None
    assert rec.monte_carlo is not None

    loaded = store.load(rec.experiment_id)
    assert loaded.experiment_id == rec.experiment_id
    assert loaded.parameter_configuration == rec.parameter_configuration

    # Random search reproducibility + >20 configs multiple-testing warning
    rand_cfg = OptimizationConfig(
        search_mode=SearchMode.RANDOM,
        objective=ObjectiveKind.EXPECTANCY,
        parameter_bounds=[
            ParameterBound(name="tp", min_value=1.0, max_value=5.0, step=0.5),
            ParameterBound(name="sl", min_value=0.5, max_value=2.0, step=0.5),
        ],
        max_random_samples=22,
        seed=123,
        min_trades=4,
    )
    r1 = research.optimize_and_research(
        train_bars=train_bars,
        validation_bars=val_bars,
        oos_bars=None,
        base_config=base_cfg,
        opt_config=rand_cfg,
        strategy_factory=factory,
    )
    r2 = research.optimize_and_research(
        train_bars=train_bars,
        validation_bars=val_bars,
        oos_bars=None,
        base_config=base_cfg,
        opt_config=rand_cfg,
        strategy_factory=factory,
    )
    assert r1.parameter_configuration == r2.parameter_configuration
    assert r1.multiple_testing.selection_bias_warning is not None


def test_monte_carlo_determinism_and_strategy_comparison() -> None:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    trades = [
        BacktestTrade(
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            entry_time=t0 + timedelta(hours=i),
            exit_time=t0 + timedelta(hours=i + 1),
            entry_price=100.0,
            exit_price=100.0 + p / 10.0,
            quantity=10.0,
            stop_loss=95.0,
            take_profit=105.0,
            gross_pnl=p,
            fees_and_slippage=0.0,
            net_pnl=p,
            r_multiple=p / 50.0,
            exit_reason="take_profit" if p > 0 else "stop_loss",
        )
        for i, p in enumerate([100.0, -50.0, 120.0, -40.0, 80.0, -60.0, 110.0])
    ]

    mc1 = run_monte_carlo(trades, initial_capital=10_000.0, simulations=100, seed=42)
    mc2 = run_monte_carlo(trades, initial_capital=10_000.0, simulations=100, seed=42)
    assert mc1 == mc2
    assert mc1.worst_simulated_drawdown_pct >= mc1.p95_max_drawdown_pct
    assert "NOT a prediction" in mc1.disclaimer

    # Compare robust strategy vs high-turnover cost-fragile/low-trade strategies
    research = StrategyResearchEngine()
    oos_bars = _bars(80)

    def steady_strat(history: list[OHLCVBar]) -> BacktestOrderIntent | None:
        if len(history) % 5 == 0:
            c = history[-1].close
            return BacktestOrderIntent(
                side=OrderSide.BUY, quantity=10.0, stop_loss=c - 1.5, take_profit=c + 2.0
            )
        return None

    def sparse_strat(history: list[OHLCVBar]) -> BacktestOrderIntent | None:
        if len(history) == 15:
            c = history[-1].close
            return BacktestOrderIntent(
                side=OrderSide.BUY, quantity=10.0, stop_loss=c - 1.5, take_profit=c + 2.0
            )
        return None

    cfg_a = HistoricalBacktestConfig(
        initial_capital=10_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="custom_callback",
        min_warmup_bars=10,
    )
    comp = research.compare_strategies(
        oos_bars=oos_bars,
        candidates=[
            ("steady_trend", cfg_a, steady_strat),
            ("sparse_unverified", cfg_a, sparse_strat),
        ],
        min_trades=5,
    )
    assert comp[0].label == "steady_trend"
    assert comp[0].qualified is True
    assert comp[1].label == "sparse_unverified"
    assert comp[1].qualified is False
