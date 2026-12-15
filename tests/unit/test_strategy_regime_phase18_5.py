"""Unit tests for Phase 18.5: Advanced Strategy Intelligence and Market Regime Detection."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.signals.schemas import RiskPolicy
from trademind.intelligence.strategy.regime_intelligence import (
    ADVANCED_STRATEGY_REGISTRY,
    AdvancedStrategyEngine,
    DetailedMarketRegime,
    MarketRegimeDetector,
    StrategySetupEvaluation,
)
from trademind.intelligence.strategy.schemas import TradeDecision


def _make_bars(
    closes: list[float],
    *,
    symbol: str = "BTCUSDT",
    timeframe: Timeframe = Timeframe.H1,
    spread: float = 0.8,
    volumes: list[float] | None = None,
    start: datetime | None = None,
    step_hours: int = 1,
) -> list[OHLCVBar]:
    t0 = start or datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    bars: list[OHLCVBar] = []
    for i, c in enumerate(closes):
        prev = closes[i - 1] if i > 0 else c - 0.2
        o = prev
        hi = max(o, c) + spread
        lo = min(o, c) - spread
        vol = volumes[i] if volumes is not None else 1000.0
        bars.append(
            OHLCVBar(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=t0 + timedelta(hours=i * step_hours),
                open=round(o, 4),
                high=round(hi, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=vol,
            )
        )
    return bars


def test_regime_detector_trending_bullish_and_bearish() -> None:
    detector = MarketRegimeDetector()

    bull_closes = [100.0 + i * 0.9 + (0.4 if i % 3 == 0 else -0.1) for i in range(80)]
    bull_bars = _make_bars(bull_closes, spread=0.6)
    bull_res = detector.detect("BTCUSDT", Timeframe.H1, bull_bars, asset_class=AssetClass.CRYPTO)
    assert bull_res.primary_regime == DetailedMarketRegime.TRENDING_BULLISH
    assert bull_res.features.ma_structure == "bullish_aligned"
    assert bull_res.features.adx is not None and bull_res.features.adx >= 22.0

    bear_closes = [200.0 - i * 0.9 - (0.4 if i % 3 == 0 else -0.1) for i in range(80)]
    bear_bars = _make_bars(bear_closes, spread=0.6)
    bear_res = detector.detect("BTCUSDT", Timeframe.H1, bear_bars, asset_class=AssetClass.CRYPTO)
    assert bear_res.primary_regime == DetailedMarketRegime.TRENDING_BEARISH
    assert bear_res.features.ma_structure == "bearish_aligned"
    assert bear_res.features.adx is not None and bear_res.features.adx >= 22.0


def test_regime_detector_sideways_low_vol_high_vol_breakout_and_uncertain() -> None:
    detector = MarketRegimeDetector()

    # Low volatility: tight range around 100 with tiny ATR
    wave = [0.0, 0.12, 0.22, 0.10, -0.05, -0.18, -0.08, 0.05]
    low_vol_closes = [100.0 + wave[i % len(wave)] for i in range(70)]
    low_vol_bars = _make_bars(low_vol_closes, symbol="EURUSD", spread=0.12)
    low_res = detector.detect("EURUSD", Timeframe.H1, low_vol_bars, asset_class=AssetClass.FOREX)
    assert low_res.primary_regime == DetailedMarketRegime.LOW_VOLATILITY

    # Sideways: moderate oscillation (NATR ~1.5%) without trend
    side_closes = [100.0 + (1.2 if i % 4 < 2 else -1.2) for i in range(70)]
    side_bars = _make_bars(side_closes, spread=0.9)
    side_res = detector.detect("BTCUSDT", Timeframe.H1, side_bars, asset_class=AssetClass.CRYPTO)
    assert side_res.primary_regime == DetailedMarketRegime.SIDEWAYS

    # High volatility: large swings with NATR >= 3.5%
    high_closes = [100.0 + (4.5 if i % 2 == 0 else -4.5) for i in range(70)]
    high_bars = _make_bars(high_closes, spread=3.0)
    high_res = detector.detect("BTCUSDT", Timeframe.H1, high_bars, asset_class=AssetClass.CRYPTO)
    assert high_res.primary_regime in {
        DetailedMarketRegime.HIGH_VOLATILITY,
        DetailedMarketRegime.UNCERTAIN_OR_UNSTABLE,
    }

    # Breakout conditions: flat compression followed by sharp range break & volume expansion
    comp = [100.0 + (0.2 if i % 2 == 0 else -0.2) for i in range(60)]
    vols = [500.0] * 60
    comp.extend([100.8, 102.0, 103.5, 105.0, 106.8])
    vols.extend([900.0, 1100.0, 1400.0, 1600.0, 2000.0])
    brk_bars = _make_bars(comp, spread=0.35, volumes=vols)
    # Give last 5 bars wider spread for TR expansion
    for idx in range(len(brk_bars) - 5, len(brk_bars)):
        b = brk_bars[idx]
        brk_bars[idx] = OHLCVBar(
            symbol=b.symbol,
            timeframe=b.timeframe,
            timestamp=b.timestamp,
            open=b.open,
            high=b.high + 1.2,
            low=b.low - 0.6,
            close=b.close,
            volume=b.volume,
        )
    brk_res = detector.detect("BTCUSDT", Timeframe.H1, brk_bars, asset_class=AssetClass.CRYPTO)
    assert brk_res.primary_regime == DetailedMarketRegime.BREAKOUT_CONDITIONS

    # Insufficient bars -> UNCERTAIN_OR_UNSTABLE
    short_res = detector.detect("BTCUSDT", Timeframe.H1, low_vol_bars[:10])
    assert short_res.primary_regime == DetailedMarketRegime.UNCERTAIN_OR_UNSTABLE


def test_registry_and_unsupported_market_or_timeframe_rejection() -> None:
    assert "trend_following" in ADVANCED_STRATEGY_REGISTRY
    assert "sr_reaction" in ADVANCED_STRATEGY_REGISTRY
    assert "liquidity_sweep_reversal" in ADVANCED_STRATEGY_REGISTRY

    engine = AdvancedStrategyEngine()
    closes = [100.0 + i * 0.5 for i in range(65)]
    fx_bars = _make_bars(closes, symbol="EURUSD", timeframe=Timeframe.M1, spread=0.5)

    # Forex does not support 1m timeframe in MARKET_PROFILES
    report = engine.evaluate("EURUSD", AssetClass.FOREX, Timeframe.M1, fx_bars)
    assert report.final_decision == TradeDecision.NO_TRADE
    assert all(not ev.eligible for ev in report.evaluations)
    assert all(
        "not supported" in " ".join(ev.rejection_reasons).lower() for ev in report.evaluations
    )

    # Index has unreliable volume by default; volume-dependent strategies must be rejected
    idx_bars = _make_bars(closes, symbol="SPX", timeframe=Timeframe.D1, spread=0.5)
    idx_report = engine.evaluate("SPX", AssetClass.INDEX, Timeframe.D1, idx_bars)
    vol_brk = next(e for e in idx_report.evaluations if e.strategy_id == "volatility_breakout")
    assert not vol_brk.eligible


def _realistic_uptrend_closes(n: int = 80) -> list[float]:
    closes: list[float] = []
    price = 100.0
    for i in range(n):
        # 4 up bars followed by 2 pullback bars keeps RSI in healthy 55-68 trend zone
        price += -0.95 if i % 6 in (4, 5) else 0.75
        closes.append(round(price, 4))
    return closes


def test_strategy_selection_and_correlated_deduplication() -> None:
    engine = AdvancedStrategyEngine()
    bull_bars = _make_bars(_realistic_uptrend_closes(80), spread=0.6)

    report = engine.evaluate("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1, bull_bars)
    assert report.regime.primary_regime == DetailedMarketRegime.TRENDING_BULLISH
    assert report.final_decision == TradeDecision.LONG
    assert report.selected_strategy_id is not None
    assert report.selected_strategy_version == "1.0.0"
    assert report.entry_price is not None
    assert report.stop_loss is not None and report.stop_loss < report.entry_price
    assert report.take_profit is not None and report.take_profit > report.entry_price
    assert report.risk_reward_ratio is not None and report.risk_reward_ratio >= 1.5

    # Correlated strategies in trend_momentum group should be deduplicated
    assert len(report.independent_supporting_strategies) >= 1
    if (
        len(
            [
                e
                for e in report.evaluations
                if e.eligible and e.correlation_group == "trend_momentum"
            ]
        )
        > 1
    ):
        assert len(report.correlated_strategies_deduplicated) >= 1


def test_conflicting_independent_strategies_default_to_no_trade() -> None:
    engine = AdvancedStrategyEngine()

    # Force one LONG (trend_momentum) and one SHORT (structure_liquidity)
    orig = engine._evaluate_single

    def fake_eval(**kwargs):  # type: ignore[no-untyped-def]
        entry = kwargs["entry"]
        if entry.strategy_id == "trend_following":
            return StrategySetupEvaluation(
                strategy_id="trend_following",
                version="1.0.0",
                correlation_group="trend_momentum",
                eligible=True,
                selected=False,
                direction=TradeDecision.LONG,
                confidence=0.80,
                entry_price=150.0,
                stop_loss=147.0,
                take_profit=156.0,
                risk_reward_ratio=2.0,
            )
        if entry.strategy_id == "sr_reaction":
            return StrategySetupEvaluation(
                strategy_id="sr_reaction",
                version="1.0.0",
                correlation_group="structure_liquidity",
                eligible=True,
                selected=False,
                direction=TradeDecision.SHORT,
                confidence=0.78,
                entry_price=150.0,
                stop_loss=153.0,
                take_profit=144.0,
                risk_reward_ratio=2.0,
            )
        return orig(**kwargs)

    engine._evaluate_single = fake_eval  # type: ignore[method-assign]
    bull_closes = [100.0 + i * 0.9 for i in range(80)]
    bull_bars = _make_bars(bull_closes, spread=0.6)
    report = engine.evaluate("BTCUSDT", AssetClass.CRYPTO, Timeframe.H1, bull_bars)
    assert report.conflict_detected is True
    assert report.final_decision == TradeDecision.NO_TRADE


def test_risk_aware_rejections_drift_blackout_and_liquidity() -> None:
    engine = AdvancedStrategyEngine()
    bull_closes = [100.0 + i * 0.9 for i in range(80)]
    bull_bars = _make_bars(bull_closes, spread=0.6)

    # Excessive entry drift from reference_price (> 1.5%)
    drift_report = engine.evaluate(
        "BTCUSDT",
        AssetClass.CRYPTO,
        Timeframe.H1,
        bull_bars,
        reference_price=bull_bars[-1].close * 1.05,
        risk_policy=RiskPolicy(min_risk_reward_ratio=1.5),
    )
    assert drift_report.final_decision == TradeDecision.NO_TRADE

    # Event blackout active
    blackout_report = engine.evaluate(
        "BTCUSDT",
        AssetClass.CRYPTO,
        Timeframe.H1,
        bull_bars,
        event_blackout_active=True,
    )
    assert blackout_report.final_decision == TradeDecision.NO_TRADE

    # Low liquidity active
    liq_report = engine.evaluate(
        "BTCUSDT",
        AssetClass.CRYPTO,
        Timeframe.H1,
        bull_bars,
        low_liquidity=True,
    )
    assert liq_report.final_decision == TradeDecision.NO_TRADE


def test_sr_reaction_and_liquidity_sweep_reversal_use_real_fields() -> None:
    from trademind.intelligence.analysis.liquidity_sr import (
        LiquiditySRReport,
        LiquiditySweepEvent,
        PriceZone,
        VolumeContextReport,
    )

    engine = AdvancedStrategyEngine()
    bull_bars = _make_bars(_realistic_uptrend_closes(80), spread=0.6)
    last_close = bull_bars[-1].close
    # Ensure last bar is bullish
    b = bull_bars[-1]
    bull_bars[-1] = OHLCVBar(
        symbol=b.symbol,
        timeframe=b.timeframe,
        timestamp=b.timestamp,
        open=last_close - 0.5,
        high=b.high,
        low=b.low,
        close=last_close,
        volume=b.volume,
    )
    fake_liq = LiquiditySRReport(
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe=Timeframe.H1,
        analyzed_at=b.timestamp,
        current_price=last_close,
        support_zones=[
            PriceZone(
                zone_type="support",
                lower_bound=last_close - 1.0,
                upper_bound=last_close + 0.5,
                midpoint=last_close - 0.25,
                reactions_count=3,
                last_reaction_at=b.timestamp,
                distance_pct=0.1,
                strength_score=0.8,
            )
        ],
        sweep_events=[
            LiquiditySweepEvent(
                kind="sell_side_sweep",
                price_level=last_close - 0.8,
                detection_timestamp=b.timestamp,
                timeframe=Timeframe.H1,
                candle_evidence="Wick sweep and reclaim",
                confirmation_status="confirmed_reversal",
                reclaimed_level=True,
                reversal_confirmed=True,
            )
        ],
        volume_report=VolumeContextReport(volume_available=True, volume_type="exchange_volume"),
    )
    rep = engine.evaluate(
        "BTCUSDT",
        AssetClass.CRYPTO,
        Timeframe.H1,
        bull_bars,
        strategy_ids={"sr_reaction", "liquidity_sweep_reversal"},
        precomputed_liq_sr=fake_liq,
    )
    sr_ev = next(e for e in rep.evaluations if e.strategy_id == "sr_reaction")
    sw_ev = next(e for e in rep.evaluations if e.strategy_id == "liquidity_sweep_reversal")
    assert sr_ev.eligible is True and sr_ev.direction == TradeDecision.LONG
    assert sw_ev.eligible is True and sw_ev.direction == TradeDecision.LONG
