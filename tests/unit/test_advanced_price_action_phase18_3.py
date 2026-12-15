"""Phase 18.3 tests for AdvancedPriceActionAnalyzer (11 patterns, FVG, OB, no lookahead)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.models import OHLCVBar, SignalDirection, Timeframe
from trademind.intelligence.analysis import AdvancedPriceActionAnalyzer, PriceActionConfig


def _bar(
    ts: datetime,
    o: float,
    h: float,
    lo: float,
    c: float,
    *,
    vol: float = 200.0,
) -> OHLCVBar:
    return OHLCVBar(
        symbol="BTCUSDT",
        timeframe=Timeframe.H1,
        timestamp=ts,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=vol,
        provider="test",
    )


@pytest.mark.unit
def test_all_11_candlestick_patterns_and_events() -> None:
    now = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
    t0 = now - timedelta(hours=30)

    # Seed neutral bars for ATR warmup
    bars = [_bar(t0 + timedelta(hours=i), 100.0, 101.0, 99.0, 100.2) for i in range(15)]

    def _next(o: float, h: float, lo: float, c: float) -> None:
        bars.append(_bar(t0 + timedelta(hours=len(bars)), o, h, lo, c))

    # Doji
    _next(100.0, 101.0, 99.0, 100.05)
    # Hammer + Pin bar (long lower wick)
    _next(100.0, 100.8, 96.0, 100.7)
    # Shooting star + Pin bar (long upper wick)
    _next(101.0, 105.0, 100.4, 100.5)
    # Bullish engulfing (bear bar then larger bull bar engulfing it)
    _next(102.0, 102.2, 100.5, 100.8)
    _next(100.6, 103.5, 100.4, 103.2)
    # Bearish engulfing
    _next(103.0, 103.8, 102.8, 103.6)
    _next(103.8, 104.0, 101.5, 101.8)
    # Inside bar
    _next(102.0, 103.0, 101.6, 102.5)
    # Outside bar
    _next(102.0, 105.0, 100.0, 104.5)
    # Morning star (large bear -> small doji/star -> strong bull above midpoint)
    _next(105.0, 105.2, 101.0, 101.2)
    _next(101.0, 101.3, 100.5, 101.1)
    _next(101.2, 104.2, 101.0, 104.0)
    # Evening star (large bull -> small star -> strong bear below midpoint)
    _next(104.0, 108.0, 103.8, 107.8)
    _next(107.9, 108.3, 107.5, 108.0)
    _next(107.9, 108.0, 104.8, 105.0)
    # Strong momentum / displacement candle
    _next(105.0, 111.2, 104.9, 111.0)

    analyzer = AdvancedPriceActionAnalyzer()
    rep = analyzer.analyze("BTCUSDT", Timeframe.H1, bars, as_of=now)

    found_patterns = {p.pattern for p in rep.patterns}
    expected_all_11 = {
        "bullish_engulfing",
        "bearish_engulfing",
        "hammer",
        "shooting_star",
        "morning_star",
        "evening_star",
        "doji",
        "inside_bar",
        "outside_bar",
        "pin_bar",
        "strong_momentum_candle",
    }
    assert expected_all_11.issubset(found_patterns)
    assert all(
        "NOT a calibrated statistical probability" in p.score_disclaimer for p in rep.patterns
    )
    assert any(ev.event_type == "bullish_displacement" for ev in rep.events)
    assert any(ev.event_type == "rejection_candle" for ev in rep.events)


@pytest.mark.unit
def test_fvg_mitigation_invalidation_order_blocks_incomplete_and_lookahead() -> None:
    now = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
    t0 = now - timedelta(hours=20)
    bars: list[OHLCVBar] = []

    # Warmup bars
    for i in range(6):
        bars.append(_bar(t0 + timedelta(hours=i), 100.0, 100.8, 99.5, 100.2))

    # Bearish candle (OB candidate) followed by strong bullish displacement creating a bullish FVG
    # c1 high = 101.0, c2 displacement, c3 low = 103.0 -> Bullish FVG [101.0, 103.0]
    bars.append(_bar(t0 + timedelta(hours=6), 100.8, 101.0, 99.8, 100.0))  # c1 (bear OB)
    bars.append(_bar(t0 + timedelta(hours=7), 100.0, 104.5, 99.9, 104.2))  # displacement
    bars.append(_bar(t0 + timedelta(hours=8), 104.2, 105.0, 103.0, 104.8))  # c3

    # Partial mitigation to 102.0 (50% of [101.0, 103.0])
    bars.append(_bar(t0 + timedelta(hours=9), 104.5, 104.6, 102.0, 103.5))

    analyzer = AdvancedPriceActionAnalyzer(
        config=PriceActionConfig(fvg_min_gap_pct=0.001, displacement_atr_min=1.2)
    )
    rep_partial = analyzer.analyze("BTCUSDT", Timeframe.H1, bars, as_of=now)
    bull_fvgs = [f for f in rep_partial.fvgs if f.direction == SignalDirection.LONG]
    assert bull_fvgs
    assert bull_fvgs[0].mitigation_pct == pytest.approx(0.5, abs=0.05)
    assert bull_fvgs[0].fully_mitigated is False
    assert bull_fvgs[0].invalidated is False
    assert rep_partial.order_blocks
    assert "not verified institutional orders" in rep_partial.order_blocks[0].label

    # Subsequent candle closes below c1.high (101.0) -> fully mitigated AND invalidated
    bars_inv = [*bars, _bar(t0 + timedelta(hours=10), 103.5, 103.6, 100.2, 100.5)]
    rep_inv = analyzer.analyze("BTCUSDT", Timeframe.H1, bars_inv, as_of=now)
    bull_inv = next(f for f in rep_inv.fvgs if f.direction == SignalDirection.LONG)
    assert bull_inv.fully_mitigated is True
    assert bull_inv.invalidated is True

    # Incomplete candle excluded & no-lookahead check
    incomplete = _bar(now - timedelta(minutes=10), 100.5, 112.0, 100.0, 111.5)
    rep_inc = analyzer.analyze("BTCUSDT", Timeframe.H1, [*bars_inv, incomplete], as_of=now)
    assert rep_inc.bars_analyzed == len(bars_inv)
    assert rep_inc.warnings

    # Prefix analysis at bar 9 matches timestamps <= bar 9
    cutoff_ts = bars[8].timestamp
    prefix_rep = analyzer.analyze("BTCUSDT", Timeframe.H1, bars[:9], as_of=now)
    assert [(p.pattern, p.timestamp) for p in prefix_rep.patterns] == [
        (p.pattern, p.timestamp) for p in rep_inv.patterns if p.timestamp <= cutoff_ts
    ]
