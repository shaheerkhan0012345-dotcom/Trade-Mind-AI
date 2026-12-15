"""Unit tests for Phase 19.2: Realistic Trade Execution Simulation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from trademind.core.models import AssetClass, OHLCVBar, OrderSide, OrderType, Timeframe
from trademind.execution.backtest import (
    FeeSchedule,
    FinancingConfig,
    HistoricalBacktestConfig,
    HistoricalBacktestRunner,
    HistoricalDataEngine,
    InstrumentConstraints,
    PositionSizingConfig,
    SimulatedOrderIntent,
    SizingMode,
    SlippageConfig,
    SlippageModelKind,
    calculate_position_size,
)


def _bars(rows: list[tuple[float, float, float, float]], vol: float = 1000.0) -> list[OHLCVBar]:
    t0 = datetime(2026, 2, 1, 0, 0, tzinfo=UTC)
    return [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=t0 + timedelta(hours=i),
            open=o,
            high=h,
            low=lo,
            close=c,
            volume=vol,
        )
        for i, (o, h, lo, c) in enumerate(rows)
    ]


def test_limit_stop_and_stop_limit_order_types_and_maker_taker_fees() -> None:
    engine = HistoricalDataEngine()
    runner = HistoricalBacktestRunner(data_engine=engine)

    # Bar 10 dips to 98.0 (fills BUY LIMIT at 98.5), Bar 11 rallies to 105.0 (hits TP=104)
    rows = [(100.0, 101.0, 99.0, 100.0)] * 10
    rows.append((100.0, 101.0, 98.0, 100.5))  # bar 10: dips to 98 -> fills limit 98.5
    rows.append((100.5, 105.0, 100.0, 104.5))  # bar 11: hits TP 104
    ds = engine.prepare_dataset(
        _bars(rows), symbol="BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1
    )

    def limit_strat(history: list[OHLCVBar]) -> SimulatedOrderIntent | None:
        if len(history) == 10:
            return SimulatedOrderIntent(
                side=OrderSide.BUY,
                order_type=OrderType.LIMIT,
                limit_price=98.5,
                quantity=10.0,
                stop_loss=95.0,
                take_profit=104.0,
                expires_after_bars=2,
            )
        return None

    cfg = HistoricalBacktestConfig(
        initial_capital=10_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="custom_callback",
        min_warmup_bars=10,
        fee_schedule=FeeSchedule(maker_fee_bps=2.0, taker_fee_bps=5.0),
        slippage_config=SlippageConfig(
            model=SlippageModelKind.FIXED_BPS, fixed_slippage_bps=0.0, spread_bps=0.0
        ),
    )
    rec = runner.run(ds, cfg, custom_strategy=limit_strat)
    assert len(rec.execution_records) == 1
    er = rec.execution_records[0]
    assert er.order_type == OrderType.LIMIT
    assert er.simulated_fill_price == 98.5  # maker limit fill without entry slippage
    assert er.fee_source == "estimated_schedule"

    # STOP_LIMIT: triggers at stop_price=102, limit_price=103; bar 10 gaps to 104 -> rejected!
    gap_rows = [(100.0, 101.0, 99.0, 100.0)] * 10
    gap_rows.append((104.0, 106.0, 103.5, 105.0))
    gap_rows.append((105.0, 106.0, 104.0, 105.5))
    gap_ds = engine.prepare_dataset(
        _bars(gap_rows), symbol="BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1
    )

    def stop_limit_strat(history: list[OHLCVBar]) -> SimulatedOrderIntent | None:
        if len(history) == 10:
            return SimulatedOrderIntent(
                side=OrderSide.BUY,
                order_type=OrderType.STOP_LIMIT,
                stop_price=102.0,
                limit_price=103.0,
                quantity=10.0,
                stop_loss=98.0,
                take_profit=108.0,
            )
        return None

    gap_rec = runner.run(gap_ds, cfg, custom_strategy=stop_limit_strat)
    assert len(gap_rec.execution_records) == 0


def test_gap_through_stop_and_intrabar_ambiguity() -> None:
    engine = HistoricalDataEngine()
    runner = HistoricalBacktestRunner(data_engine=engine)

    # Bar 10 enters at 100, Bar 11 gaps down to open=90 (worse than SL=95!)
    rows = [(100.0, 101.0, 99.0, 100.0)] * 10
    rows.append((100.0, 101.0, 99.5, 100.2))  # bar 10: entry 100
    rows.append((90.0, 91.0, 89.0, 90.5))  # bar 11: gap through SL=95
    ds = engine.prepare_dataset(
        _bars(rows), symbol="BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1
    )

    def mkt_strat(history: list[OHLCVBar]) -> SimulatedOrderIntent | None:
        if len(history) == 10:
            return SimulatedOrderIntent(
                side=OrderSide.BUY, quantity=10.0, stop_loss=95.0, take_profit=105.0
            )
        return None

    cfg = HistoricalBacktestConfig(
        initial_capital=10_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="custom_callback",
        min_warmup_bars=10,
        fee_schedule=FeeSchedule(maker_fee_bps=0.0, taker_fee_bps=0.0),
        slippage_config=SlippageConfig(
            model=SlippageModelKind.FIXED_BPS,
            fixed_slippage_bps=0.0,
            spread_bps=0.0,
            high_volatility_multiplier=1.0,
        ),
    )
    rec = runner.run(ds, cfg, custom_strategy=mkt_strat)
    assert rec.execution_records[0].execution_reason == "gap_stop_loss"
    assert rec.execution_records[0].exit_price == 90.0
    assert rec.execution_records[0].net_pnl == -100.0

    # Intrabar ambiguity: Bar 11 hits BOTH SL=95 and TP=105 -> conservative SL wins
    amb_rows = [(100.0, 101.0, 99.0, 100.0)] * 10
    amb_rows.append((100.0, 101.0, 99.5, 100.2))
    amb_rows.append((100.2, 108.0, 93.0, 107.0))
    amb_ds = engine.prepare_dataset(
        _bars(amb_rows), symbol="BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1
    )
    amb_rec = runner.run(amb_ds, cfg, custom_strategy=mkt_strat)
    assert amb_rec.ambiguous_bars_count == 1
    assert amb_rec.execution_records[0].execution_reason == "stop_loss_ambiguous_bar"
    assert amb_rec.execution_records[0].net_pnl < 0


def test_realistic_friction_and_financing_reduce_net_pnl() -> None:
    engine = HistoricalDataEngine()
    runner = HistoricalBacktestRunner(data_engine=engine)

    # Hold 24 hours (3x 8h funding periods) then hit TP
    rows = [(100.0, 101.0, 99.0, 100.0)] * 10
    rows.append((100.0, 101.0, 99.5, 100.5))  # bar 10: entry
    rows.extend([(100.5, 102.0, 99.5, 101.0)] * 23)
    rows.append((101.0, 106.0, 100.5, 105.5))  # bar 34: TP=105
    ds = engine.prepare_dataset(
        _bars(rows, vol=200.0),
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
    )

    def mkt_strat(history: list[OHLCVBar]) -> SimulatedOrderIntent | None:
        if len(history) == 10:
            return SimulatedOrderIntent(
                side=OrderSide.BUY, quantity=20.0, stop_loss=95.0, take_profit=105.0
            )
        return None

    zero_cfg = HistoricalBacktestConfig(
        initial_capital=10_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="custom_callback",
        min_warmup_bars=10,
        fee_schedule=FeeSchedule(maker_fee_bps=0.0, taker_fee_bps=0.0),
        slippage_config=SlippageConfig(fixed_slippage_bps=0.0, spread_bps=0.0),
    )
    real_cfg = HistoricalBacktestConfig(
        initial_capital=10_000.0,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        strategy_id="custom_callback",
        min_warmup_bars=10,
        fee_schedule=FeeSchedule(maker_fee_bps=2.0, taker_fee_bps=5.0, min_fee_per_order=1.0),
        slippage_config=SlippageConfig(
            model=SlippageModelKind.VOLUME_SENSITIVE,
            fixed_slippage_bps=3.0,
            spread_bps=4.0,
            volume_impact_factor=20.0,
        ),
        financing_config=FinancingConfig(
            crypto_funding_rate_per_8h_bps=3.0,
            financing_data_available=True,
        ),
    )

    zero_rec = runner.run(ds, zero_cfg, custom_strategy=mkt_strat)
    real_rec = runner.run(ds, real_cfg, custom_strategy=mkt_strat)
    assert real_rec.execution_records[0].fees > 0
    assert real_rec.execution_records[0].slippage_cost > 0
    assert real_rec.execution_records[0].financing_cost > 0
    assert real_rec.result.final_equity < zero_rec.result.final_equity


def test_market_specific_position_sizing_and_rejections() -> None:
    # Contract multiplier + lot size + precision
    qty, rej = calculate_position_size(
        equity=50_000.0,
        entry_price=2000.0,
        stop_loss=1980.0,
        sizing=PositionSizingConfig(mode=SizingMode.FIXED_RISK_PCT, risk_per_trade_pct=1.0),
        constraints=InstrumentConstraints(
            contract_multiplier=10.0, lot_size=1.0, min_quantity=1.0, quantity_precision=0
        ),
    )
    # Risk = 500; risk per contract = 20 * 10 = 200 -> 2.5 -> floored to 2 lots
    assert rej is None
    assert qty == 2.0

    # Volatility-adjusted sizing scales down when ATR > target_volatility_pct
    vol_qty, vol_rej = calculate_position_size(
        equity=50_000.0,
        entry_price=100.0,
        stop_loss=95.0,
        sizing=PositionSizingConfig(
            mode=SizingMode.VOLATILITY_ADJUSTED, risk_per_trade_pct=1.0, target_volatility_pct=1.0
        ),
        constraints=InstrumentConstraints(lot_size=1.0, min_quantity=1.0, quantity_precision=0),
        atr_value=5.0,  # 5% ATR -> 0.2x scale
    )
    assert vol_rej is None
    assert vol_qty == 20.0

    # Reject impossible tiny equity below min_quantity
    bad_qty, bad_rej = calculate_position_size(
        equity=10.0,
        entry_price=100.0,
        stop_loss=95.0,
        sizing=PositionSizingConfig(mode=SizingMode.FIXED_RISK_PCT, risk_per_trade_pct=1.0),
        constraints=InstrumentConstraints(lot_size=1.0, min_quantity=1.0, quantity_precision=0),
    )
    assert bad_qty == 0.0
    assert bad_rej is not None
