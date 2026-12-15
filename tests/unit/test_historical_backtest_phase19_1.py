"""Unit tests for Phase 19.1: Professional Historical Backtesting Engine."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.exceptions import ExecutionError
from trademind.core.models import AssetClass, OHLCVBar, OrderSide, Timeframe
from trademind.execution.backtest import (
    BacktestOrderIntent,
    BacktestStore,
    HistoricalBacktestConfig,
    HistoricalBacktestRunner,
    HistoricalDataEngine,
)


def _bars_from_ohlc(
    rows: list[tuple[float, float, float, float]],
    *,
    symbol: str = "BTCUSDT",
    timeframe: Timeframe = Timeframe.H1,
    start: datetime | None = None,
) -> list[OHLCVBar]:
    t0 = start or datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    return [
        OHLCVBar(
            symbol=symbol,
            timeframe=timeframe,
            timestamp=t0 + timedelta(hours=i),
            open=o,
            high=h,
            low=lo,
            close=c,
            volume=1000.0,
        )
        for i, (o, h, lo, c) in enumerate(rows)
    ]


def test_historical_data_engine_validation_gaps_duplicates_csv_and_dates(tmp_path: Path) -> None:
    engine = HistoricalDataEngine()
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)

    csv_path = tmp_path / "btc_1h.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["timestamp", "open", "high", "low", "close", "volume"])
        # Valid bar 0
        writer.writerow([t0.isoformat(), "100", "102", "99", "101", "500"])
        # Duplicate bar 0
        writer.writerow([t0.isoformat(), "100", "102", "99", "101", "500"])
        # Invalid bar (high < low)
        writer.writerow([(t0 + timedelta(hours=1)).isoformat(), "101", "98", "105", "100", "500"])
        # Missing hour 1 & 2 -> bar at hour 3 creates a gap
        writer.writerow([(t0 + timedelta(hours=3)).isoformat(), "101", "104", "100", "103", "600"])
        # Future incomplete bar relative to as_of = t0 + 4h
        writer.writerow([(t0 + timedelta(hours=4)).isoformat(), "103", "105", "102", "104", "700"])

    ds = engine.load_from_file(
        csv_path,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        start_date=t0,
        end_date=t0 + timedelta(hours=5),
        as_of=t0 + timedelta(hours=4),
    )
    assert ds.coverage.valid_closed_bars == 2
    assert ds.coverage.duplicate_bars_removed == 1
    assert ds.coverage.invalid_bars_rejected == 1
    assert ds.coverage.incomplete_bars_filtered == 1
    assert ds.coverage.missing_candle_gaps == 1

    # Date range filtering
    ds_filtered = engine.prepare_dataset(
        ds.bars,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        start_date=t0 + timedelta(hours=2),
        end_date=t0 + timedelta(hours=4),
    )
    assert len(ds_filtered.bars) == 1
    assert ds_filtered.bars[0].timestamp == t0 + timedelta(hours=3)

    # Index non-tradable flag
    idx_ds = engine.prepare_dataset(
        ds.bars,
        symbol="SPX",
        asset_class=AssetClass.INDEX,
        timeframe=Timeframe.D1,
    )
    assert idx_ds.coverage.directly_tradable is False


def test_winning_tp_and_losing_sl_with_lookahead_prevention(tmp_path: Path) -> None:
    engine = HistoricalDataEngine()
    store = BacktestStore(tmp_path / "bt")
    runner = HistoricalBacktestRunner(data_engine=engine, store=store)

    # Warmup 10 bars, signal at bar 9 (close=100), fill at bar 10 open=101, TP=106 hit at bar 11
    rows = [(100.0, 101.0, 99.0, 100.0)] * 10
    rows.append((101.0, 103.0, 100.0, 102.0))  # bar 10: entry at open=101
    rows.append((102.0, 107.0, 101.5, 106.5))  # bar 11: hits TP=106
    rows.append((106.5, 107.5, 105.0, 106.0))  # bar 12
    bars = _bars_from_ohlc(rows)
    ds = engine.prepare_dataset(
        bars, symbol="BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1
    )

    seen_lengths: list[int] = []

    def tp_strat(history: list[OHLCVBar]) -> BacktestOrderIntent | None:
        seen_lengths.append(len(history))
        if len(history) == 10:
            return BacktestOrderIntent(
                side=OrderSide.BUY, quantity=10.0, stop_loss=96.0, take_profit=106.0
            )
        return None

    cfg = HistoricalBacktestConfig(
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
    rec = runner.run(ds, cfg, custom_strategy=tp_strat, persist=True)
    # Lookahead check: strategy only called when < max_open_positions and only sees history[:i+1]
    assert seen_lengths == [10, 12]
    assert len(rec.result.trades) == 1
    trade = rec.result.trades[0]
    assert trade.exit_reason == "take_profit"
    assert trade.entry_price == 101.0
    assert trade.exit_price == 106.0
    assert trade.net_pnl == 50.0
    assert rec.result.final_equity == 10_050.0

    loaded = store.load(rec.backtest_id)
    assert loaded.backtest_id == rec.backtest_id
    assert loaded.result.final_equity == 10_050.0

    # Losing trade & conservative SL-before-TP when same bar hits both SL and TP
    loss_rows = [(100.0, 101.0, 99.0, 100.0)] * 10
    loss_rows.append((100.0, 101.0, 99.5, 100.5))  # bar 10: entry at 100
    loss_rows.append((100.5, 108.0, 94.0, 107.0))  # bar 11: hits BOTH SL=95 and TP=106 -> SL wins
    loss_ds = engine.prepare_dataset(
        _bars_from_ohlc(loss_rows),
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
    )
    loss_rec = runner.run(loss_ds, cfg, custom_strategy=tp_strat)
    assert len(loss_rec.result.trades) == 1
    assert loss_rec.result.trades[0].exit_reason in ("stop_loss", "stop_loss_ambiguous_bar")
    assert loss_rec.result.trades[0].net_pnl < 0


def test_multiple_concurrent_positions_and_config_validation() -> None:
    engine = HistoricalDataEngine()
    runner = HistoricalBacktestRunner(data_engine=engine)

    rows = [(100.0, 101.0, 99.0, 100.0)] * 14
    ds = engine.prepare_dataset(
        _bars_from_ohlc(rows),
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
    )

    def multi_strat(history: list[OHLCVBar]) -> BacktestOrderIntent | None:
        if len(history) in (10, 11, 12):
            return BacktestOrderIntent(
                side=OrderSide.BUY, quantity=5.0, stop_loss=90.0, take_profit=120.0
            )
        return None

    cfg = HistoricalBacktestConfig(
        initial_capital=10_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="custom_callback",
        max_open_positions=2,
        min_warmup_bars=10,
    )
    rec = runner.run(ds, cfg, custom_strategy=multi_strat)
    # Capped at max_open_positions=2 even though strategy emitted 3 signals
    assert len(rec.result.trades) == 2
    assert all(t.exit_reason == "end_of_data" for t in rec.result.trades)

    # Invalid date range rejected
    with pytest.raises(ValueError):
        HistoricalBacktestConfig(
            symbol="BTCUSDT",
            asset_class=AssetClass.CRYPTO,
            timeframe=Timeframe.H1,
            start_date=datetime(2026, 2, 1, tzinfo=UTC),
            end_date=datetime(2026, 1, 1, tzinfo=UTC),
        )

    # Unsupported timeframe rejected
    fx_cfg = HistoricalBacktestConfig(
        symbol="EURUSD",
        asset_class=AssetClass.FOREX,
        timeframe=Timeframe.M1,
        min_warmup_bars=10,
    )
    with pytest.raises(ExecutionError):
        runner.run(ds, fx_cfg)


def test_builtin_strategy_backtest_integration() -> None:
    engine = HistoricalDataEngine()
    runner = HistoricalBacktestRunner(data_engine=engine)

    # 80-bar healthy uptrend so trend_following can trigger and execute causally
    price = 100.0
    rows: list[tuple[float, float, float, float]] = []
    for i in range(80):
        prev = price
        price += -0.65 if i % 8 in (5, 6, 7) else 0.90
        hi = max(prev, price) + 0.6
        lo = min(prev, price) - 0.6
        rows.append((round(prev, 4), round(hi, 4), round(lo, 4), round(price, 4)))

    ds = engine.prepare_dataset(
        _bars_from_ohlc(rows),
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
    )
    cfg = HistoricalBacktestConfig(
        initial_capital=50_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="trend_following",
        min_warmup_bars=55,
    )
    rec = runner.run(ds, cfg)
    assert rec.strategy_name == "trend_following"
    assert rec.result.simulated is True
    assert rec.result.bars_processed == 80
    assert len(rec.result.trades) >= 1
