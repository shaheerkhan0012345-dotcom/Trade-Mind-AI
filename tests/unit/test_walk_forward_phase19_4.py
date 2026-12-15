"""Unit tests for Phase 19.4: Walk-Forward Testing and Out-of-Sample Validation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from trademind.core.models import AssetClass, OHLCVBar, OrderSide, Timeframe
from trademind.execution.backtest import (
    BacktestOrderIntent,
    HistoricalBacktestConfig,
    HistoricalDataEngine,
    ValidationStatus,
    WalkForwardConfig,
    WalkForwardMode,
    WalkForwardValidator,
)


def _uptrend_bars(n: int = 160) -> list[OHLCVBar]:
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    bars: list[OHLCVBar] = []
    px = 100.0
    for i in range(n):
        o = px
        px += 0.5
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


def test_rolling_walk_forward_chronological_splits_and_parameter_isolation() -> None:
    engine = HistoricalDataEngine()
    validator = WalkForwardValidator(data_engine=engine)
    bars = _uptrend_bars(160)
    ds = engine.prepare_dataset(
        bars, symbol="BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1
    )

    seen_max_timestamps: list[datetime] = []

    def factory(params: dict[str, Any]):  # type: ignore[no-untyped-def]
        tp_dist = float(params.get("tp_dist", 2.0))

        def strat(history: list[OHLCVBar]) -> BacktestOrderIntent | None:
            seen_max_timestamps.append(history[-1].timestamp)
            if len(history) % 3 == 0:
                c = history[-1].close
                return BacktestOrderIntent(
                    side=OrderSide.BUY, quantity=10.0, stop_loss=c - 1.5, take_profit=c + tp_dist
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
    wf_cfg = WalkForwardConfig(
        mode=WalkForwardMode.ROLLING,
        train_bars=40,
        validation_bars=20,
        test_bars=20,
        step_bars=20,
        parameter_grid=[{"tp_dist": 1.0}, {"tp_dist": 2.0}],
        min_oos_trades_total=6,
        min_oos_profit_factor=1.1,
    )
    report = validator.evaluate(ds, base_cfg, wf_cfg, strategy_factory=factory)

    assert report.window_count == 5
    assert report.status == ValidationStatus.PASSED_CONFIGURED_VALIDATION
    assert report.combined_oos_result is not None
    assert len(report.stage_comparisons) == 3
    assert report.robustness is not None

    # Verify strict chronological separation in every window
    for w in report.windows:
        assert w.train.end_timestamp < w.validation.start_timestamp
        assert w.validation.end_timestamp < w.out_of_sample.start_timestamp
        assert w.selected_params == {"tp_dist": 2.0}

    # Window 0 train bars ended at index 39; verify no later bar leaked into window 0 train
    assert bars[39].timestamp < report.windows[0].validation.start_timestamp


def test_expanding_walk_forward_and_insufficient_or_failing_statuses() -> None:
    engine = HistoricalDataEngine()
    validator = WalkForwardValidator(data_engine=engine)
    bars = _uptrend_bars(120)
    ds = engine.prepare_dataset(
        bars, symbol="BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1
    )

    # Insufficient data case
    short_ds = engine.prepare_dataset(
        bars[:30], symbol="BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1
    )
    base_cfg = HistoricalBacktestConfig(
        initial_capital=10_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="custom_callback",
        min_warmup_bars=10,
    )
    wf_cfg = WalkForwardConfig(
        mode=WalkForwardMode.EXPANDING,
        train_bars=40,
        validation_bars=20,
        test_bars=20,
        min_oos_trades_total=4,
    )
    insuff = validator.evaluate(short_ds, base_cfg, wf_cfg)
    assert insuff.status == ValidationStatus.INSUFFICIENT_DATA

    # Failing strategy (always shorts an uptrend -> negative OOS net profit)
    def bad_factory(params: dict[str, Any]):  # type: ignore[no-untyped-def]
        def strat(history: list[OHLCVBar]) -> BacktestOrderIntent | None:
            if len(history) % 4 == 0:
                c = history[-1].close
                return BacktestOrderIntent(
                    side=OrderSide.SELL, quantity=10.0, stop_loss=c + 1.0, take_profit=c - 2.0
                )
            return None

        return strat

    failed = validator.evaluate(ds, base_cfg, wf_cfg, strategy_factory=bad_factory)
    assert failed.status == ValidationStatus.FAILED_VALIDATION
    assert failed.windows[1].train.bar_count > failed.windows[0].train.bar_count
