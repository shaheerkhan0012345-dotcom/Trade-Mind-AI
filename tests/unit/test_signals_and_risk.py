"""Unit tests for asset-aware position sizing, risk management, and signal generation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.exceptions import RiskLimitExceededError
from trademind.core.interfaces import SignalGenerator
from trademind.core.models import AssetClass, MarketRegime, OHLCVBar, Timeframe
from trademind.intelligence.signals import (
    InstrumentSpec,
    PortfolioState,
    RiskManagementEngine,
    RiskPolicy,
    TradeSignalGenerator,
    render_signal_markdown,
)
from trademind.intelligence.strategy import (
    AccountConstraints,
    AnalysisRequest,
    CentralIntelligenceEngine,
    TradeDecision,
    TradingStyle,
)


@pytest.mark.unit
def test_position_sizing_across_asset_classes() -> None:
    engine = RiskManagementEngine(RiskPolicy(max_risk_per_trade_pct=1.0, max_exposure_pct=200.0))
    portfolio = PortfolioState(account_equity=100_000.0)

    # 1. Equity linear sizing with zero fees/slippage -> exact 1000 / 2.0 = 500 shares
    eq_spec = InstrumentSpec(
        symbol="AAPL",
        asset_class=AssetClass.EQUITY,
        fee_bps_per_side=0.0,
        slippage_bps_per_side=0.0,
    )
    eq_res = engine.calculate_position_size(
        direction=TradeDecision.LONG,
        entry_price=50.0,
        stop_loss=48.0,
        spec=eq_spec,
        portfolio=portfolio,
    )
    assert eq_res.approved is True
    assert eq_res.position_size == 500.0
    assert eq_res.risk_amount == 1000.0

    # 2. Futures contract multiplier (ES = 50x): 4-point stop = $200/contract -> 5 contracts
    fut_spec = InstrumentSpec(
        symbol="ES",
        asset_class=AssetClass.INDEX,
        contract_multiplier=50.0,
        fee_bps_per_side=0.0,
        slippage_bps_per_side=0.0,
        leverage=10.0,
    )
    fut_res = engine.calculate_position_size(
        direction=TradeDecision.LONG,
        entry_price=5000.0,
        stop_loss=4996.0,
        spec=fut_spec,
        portfolio=PortfolioState(account_equity=100_000.0),
    )
    # Exposure cap: 200% of 100k = 200k; 1 ES notional = 250k -> capped by max_exposure_pct
    assert fut_res.approved is True
    assert fut_res.size_unit == "contracts"
    assert any("max_exposure_pct" in w for w in fut_res.warnings)

    # 3. Forex lots: EUR/USD 25-pip stop, $10/pip/lot -> 1000 / 250 = 4.0 standard lots
    fx_spec = InstrumentSpec(
        symbol="EUR/USD",
        asset_class=AssetClass.FOREX,
        pip_size=0.0001,
        pip_value_per_lot=10.0,
        lot_units=100_000.0,
        fee_bps_per_side=0.0,
        slippage_bps_per_side=0.0,
        leverage=20.0,
    )
    fx_res = engine.calculate_position_size(
        direction=TradeDecision.LONG,
        entry_price=1.0850,
        stop_loss=1.0825,
        spec=fx_spec,
        portfolio=portfolio,
    )
    assert fx_res.approved is True
    assert fx_res.size_unit == "lots"
    assert fx_res.position_size <= 4.0


@pytest.mark.unit
def test_risk_circuit_breakers_volatility_scaling_and_invalid_inputs() -> None:
    engine = RiskManagementEngine(
        RiskPolicy(
            max_daily_loss_pct=3.0,
            max_drawdown_pct=10.0,
            max_correlated_positions=2,
        )
    )
    spec = InstrumentSpec(
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        fee_bps_per_side=0.0,
        slippage_bps_per_side=0.0,
        leverage=5.0,
        maintenance_margin_rate=0.05,
    )

    # Daily loss circuit breaker
    res_daily = engine.calculate_position_size(
        direction=TradeDecision.LONG,
        entry_price=100.0,
        stop_loss=95.0,
        spec=spec,
        portfolio=PortfolioState(account_equity=100_000.0, daily_pnl_pct=-3.1),
    )
    assert res_daily.approved is False
    assert any("Daily loss limit" in r for r in res_daily.rejection_reasons)

    # Drawdown circuit breaker
    res_dd = engine.calculate_position_size(
        direction=TradeDecision.LONG,
        entry_price=100.0,
        stop_loss=95.0,
        spec=spec,
        portfolio=PortfolioState(account_equity=100_000.0, current_drawdown_pct=10.5),
    )
    assert res_dd.approved is False
    assert any("Max drawdown" in r for r in res_dd.rejection_reasons)

    # Correlated exposure cap
    res_corr = engine.calculate_position_size(
        direction=TradeDecision.LONG,
        entry_price=100.0,
        stop_loss=95.0,
        spec=spec,
        portfolio=PortfolioState(account_equity=100_000.0, open_symbols=["ETHUSDT", "SOLUSDT"]),
        correlated_symbols=["ETHUSDT", "SOLUSDT"],
    )
    assert res_corr.approved is False
    assert any("Correlated exposure" in r for r in res_corr.rejection_reasons)

    # High volatility regime halves position size
    res_vol = engine.calculate_position_size(
        direction=TradeDecision.LONG,
        entry_price=100.0,
        stop_loss=95.0,
        spec=spec,
        portfolio=PortfolioState(account_equity=100_000.0),
        regime=MarketRegime.HIGH_VOLATILITY,
    )
    assert res_vol.approved is True
    assert res_vol.volatility_scale_factor == 0.5
    assert res_vol.estimated_liquidation_price is not None

    with pytest.raises(RiskLimitExceededError):
        engine.calculate_position_size(
            direction=TradeDecision.LONG,
            entry_price=0.0,
            stop_loss=95.0,
            spec=spec,
            portfolio=PortfolioState(account_equity=100_000.0),
        )


@pytest.mark.unit
def test_signal_generator_json_markdown_and_no_trade() -> None:
    base_ts = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=base_ts + timedelta(hours=i),
            open=100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            high=100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0 + 2.5,
            low=100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0 - 0.5,
            close=100.0
            + offsets[i % len(offsets)]
            + (i // len(offsets)) * 6.0
            + (4.0 if i == 34 else 1.5),
            volume=4000.0 if i == 34 else 1500.0,
        )
        for i in range(35)
    ]
    analysis_dt = bars[-1].timestamp + timedelta(hours=2)

    req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        exchange="Binance",
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        account=AccountConstraints(account_equity=100_000.0, max_risk_per_trade_pct=1.0),
        analysis_date=analysis_dt,
    )
    pipeline = CentralIntelligenceEngine()
    decision_rep = pipeline.run(req, ltf_bars=bars)

    gen = TradeSignalGenerator()
    assert isinstance(gen, SignalGenerator)

    spec = InstrumentSpec(symbol="BTCUSDT", asset_class=AssetClass.CRYPTO)
    sig = gen.generate_from_decision(
        decision_rep,
        spec=spec,
        portfolio=PortfolioState(account_equity=100_000.0),
        exchange_or_provider="Binance",
    )
    assert sig.direction == TradeDecision.LONG
    assert sig.take_profit_1 is not None
    assert sig.take_profit_2 is not None
    assert sig.take_profit_3 is not None
    assert (
        "NOT a calibrated historical win probability" in sig.confidence_assessment.calibration_note
    )
    assert sig.to_core_signal() is not None

    md = render_signal_markdown(sig)
    assert "# TradeMind AI Signal — BTCUSDT (LONG)" in md
    assert "Take-Profit 1 / 2 / 3" in md
    assert '"asset": "BTCUSDT"' in sig.model_dump_json(indent=2)

    # Exhausted daily loss -> forced NO_TRADE signal
    sig_blocked = gen.generate_from_decision(
        decision_rep,
        spec=spec,
        portfolio=PortfolioState(account_equity=100_000.0, daily_pnl_pct=-5.0),
        exchange_or_provider="Binance",
    )
    assert sig_blocked.direction == TradeDecision.NO_TRADE
    assert sig_blocked.to_core_signal() is None
