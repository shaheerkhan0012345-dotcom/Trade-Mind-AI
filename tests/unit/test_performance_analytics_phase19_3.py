"""Unit tests for Phase 19.3: Advanced Strategy Performance Analytics."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from trademind.core.models import AssetClass, OHLCVBar, OrderSide, Timeframe
from trademind.execution.backtest import (
    BacktestRecord,
    BacktestResult,
    BacktestTrade,
    DatasetCoverageReport,
    HistoricalBacktestConfig,
    PerformanceAnalyticsEngine,
    compute_performance_metrics,
)


def _make_record(
    pnls: list[float],
    *,
    init_cap: float = 10_000.0,
    bars_count: int = 25,
) -> tuple[BacktestRecord, list[OHLCVBar]]:
    t0 = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)
    bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=t0 + timedelta(hours=i),
            open=100.0 + i,
            high=102.0 + i,
            low=99.0 + i,
            close=101.0 + i,
            volume=1000.0,
        )
        for i in range(bars_count)
    ]

    equity = init_cap
    curve = [equity]
    trades: list[BacktestTrade] = []
    for idx, pnl in enumerate(pnls):
        equity += pnl
        curve.append(equity)
        entry_t = t0 + timedelta(hours=idx * 2)
        exit_t = entry_t + timedelta(hours=2)
        trades.append(
            BacktestTrade(
                symbol="BTCUSDT",
                side=OrderSide.BUY if idx % 2 == 0 else OrderSide.SELL,
                entry_time=entry_t,
                exit_time=exit_t,
                entry_price=100.0,
                exit_price=100.0 + (pnl / 10.0),
                quantity=10.0,
                stop_loss=95.0 if idx % 2 == 0 else 105.0,
                take_profit=110.0 if idx % 2 == 0 else 90.0,
                gross_pnl=pnl,
                fees_and_slippage=0.0,
                net_pnl=pnl,
                r_multiple=pnl / 50.0,
                exit_reason="take_profit" if pnl > 0 else "stop_loss",
            )
        )

    cfg = HistoricalBacktestConfig(
        initial_capital=init_cap,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="trend_following",
    )
    cov = DatasetCoverageReport(
        dataset_id="DS-TEST",
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        valid_closed_bars=bars_count,
        start_timestamp=bars[0].timestamp,
        end_timestamp=bars[-1].timestamp,
    )
    res = BacktestResult(
        simulated=True,
        initial_capital=init_cap,
        final_equity=equity,
        bars_processed=bars_count,
        trades=trades,
        equity_curve=curve,
        metrics=compute_performance_metrics(trades, curve, bars_processed=bars_count),
    )
    rec = BacktestRecord(
        backtest_id="BT-TEST01",
        strategy_name="trend_following",
        strategy_version="1.0.0",
        configuration=cfg,
        dataset_id="DS-TEST",
        coverage=cov,
        date_range={
            "start": bars[0].timestamp.isoformat(),
            "end": bars[-1].timestamp.isoformat(),
        },
        execution_assumptions={"fill_model": "next_bar_open"},
        started_at=t0,
        completed_at=t0,
        result=res,
    )
    return rec, bars


def test_hand_verified_mixed_trades_and_benchmarks() -> None:
    # 6 trades: +400, -100, -100, +300, +200, -50 -> net +650, gross_p=900, gross_l=250
    rec, bars = _make_record([400.0, -100.0, -100.0, 300.0, 200.0, -50.0], init_cap=10_000.0)
    engine = PerformanceAnalyticsEngine(min_risk_metric_observations=5, min_segment_trades=5)
    report = engine.analyze(rec, bars=bars)

    assert report.core.total_trades == 6
    assert report.core.winning_trades == 3
    assert report.core.losing_trades == 3
    assert report.core.win_rate_pct == 50.0
    assert report.core.gross_profit == 900.0
    assert report.core.gross_loss == 250.0
    assert report.core.net_profit == 650.0
    assert report.core.total_return_pct == 6.5
    assert report.core.avg_winning_trade == 300.0
    assert round(report.core.avg_losing_trade, 2) == 83.33
    assert report.core.profit_factor == 3.6
    assert round(report.core.expectancy, 2) == 108.33
    assert report.core.avg_trade_duration_hours == 2.0

    # Peak after +400 is 10_400; two -100 losses -> 10_200 -> dd = 200/10_400 = 1.9231%
    assert report.risk.max_drawdown_abs == 200.0
    assert round(report.risk.max_drawdown_pct, 4) == 1.9231
    assert report.risk.max_drawdown_duration_bars == 2
    assert report.risk.max_consecutive_losses == 2
    assert report.risk.max_consecutive_wins == 2
    assert report.risk.largest_loss == 100.0
    assert report.risk.sharpe_ratio is not None
    assert report.risk.sortino_ratio is not None
    assert report.risk.calmar_ratio is not None

    # Benchmarks: bars[0].open=100, bars[-1].close=125 -> +25%
    assert report.benchmark.buy_and_hold_return_pct == 25.0
    assert report.benchmark.cash_baseline_return_pct == 0.0
    assert report.benchmark.excess_vs_cash_pct == 6.5
    assert "does NOT guarantee" in report.caution.non_guarantee_disclaimer

    # Segmentation includes direction long/short and reliability flags
    long_seg = next(
        s for s in report.segmentation if s.dimension == "direction" and s.segment == "long"
    )
    assert long_seg.trade_count == 3
    assert long_seg.statistically_reliable is False


def test_zero_trades_all_winning_and_all_losing_edge_cases() -> None:
    engine = PerformanceAnalyticsEngine(min_risk_metric_observations=5)

    # Zero-trade dataset
    zero_rec, bars = _make_record([])
    zero_rep = engine.analyze(zero_rec, bars=bars)
    assert zero_rep.core.total_trades == 0
    assert zero_rep.core.profit_factor is None
    assert zero_rep.core.avg_reward_to_risk is None
    assert zero_rep.risk.sharpe_ratio is None
    assert zero_rep.risk.insufficient_observations_note is not None

    # All-winning dataset (5 wins -> zero gross loss -> profit_factor is None, max_dd=0)
    win_rec, _ = _make_record([100.0, 150.0, 200.0, 120.0, 180.0])
    win_rep = engine.analyze(win_rec, bars=bars)
    assert win_rep.core.win_rate_pct == 100.0
    assert win_rep.core.gross_loss == 0.0
    assert win_rep.core.profit_factor is None
    assert win_rep.risk.max_drawdown_pct == 0.0
    assert win_rep.risk.max_consecutive_wins == 5
    assert win_rep.risk.max_consecutive_losses == 0

    # All-losing dataset (5 losses)
    loss_rec, _ = _make_record([-100.0, -50.0, -200.0, -80.0, -70.0])
    loss_rep = engine.analyze(loss_rec, bars=bars)
    assert loss_rep.core.win_rate_pct == 0.0
    assert loss_rep.core.gross_profit == 0.0
    assert loss_rep.core.profit_factor == 0.0
    assert loss_rep.risk.max_consecutive_losses == 5
    assert loss_rep.risk.largest_loss == 200.0
    assert loss_rep.diagnostics.common_losing_patterns

    # Insufficient observations (< 5 trades) -> risk ratios suppressed
    few_rec, _ = _make_record([100.0, -50.0])
    few_rep = engine.analyze(few_rec, bars=bars)
    assert few_rep.risk.sharpe_ratio is None
    assert few_rep.risk.sortino_ratio is None
    assert few_rep.risk.calmar_ratio is None
    assert few_rep.risk.insufficient_observations_note is not None
