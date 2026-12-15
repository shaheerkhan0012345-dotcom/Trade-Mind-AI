"""Phase 18.1 tests for AdvancedMarketStructureAnalyzer (swings, trend, BOS, CHoCH, range)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.exceptions import AnalysisError
from trademind.core.models import OHLCVBar, SignalDirection, Timeframe
from trademind.intelligence.analysis import (
    AdvancedMarketStructureAnalyzer,
    TrendClassification,
)


def _bars_from_closes(
    closes: list[float],
    *,
    timeframe: Timeframe = Timeframe.H1,
    now: datetime,
    wick_spikes: dict[int, tuple[float, float]] | None = None,
) -> list[OHLCVBar]:
    step = {
        Timeframe.M15: timedelta(minutes=15),
        Timeframe.H1: timedelta(hours=1),
        Timeframe.H4: timedelta(hours=4),
    }.get(timeframe, timedelta(hours=1))
    spikes = wick_spikes or {}
    bars: list[OHLCVBar] = []
    for i, c in enumerate(closes):
        ts = now - step * (len(closes) - i + 1)
        c_open = c - 0.3
        hi_sp, lo_sp = spikes.get(i, (0.0, 0.0))
        bars.append(
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=timeframe,
                timestamp=ts,
                open=c_open,
                high=c + 0.5 + hi_sp,
                low=c - 0.5 - lo_sp,
                close=c,
                volume=100.0 + i,
                provider="test",
            )
        )
    return bars


@pytest.mark.unit
def test_bullish_bearish_and_choch_structures() -> None:
    now = datetime.now(tz=UTC)
    analyzer = AdvancedMarketStructureAnalyzer()

    # Bullish zigzag: rising highs and rising lows -> HH/HL + bullish BOS
    bull_closes = [
        100,
        102,
        105,
        103,
        101,
        104,
        108,
        111,
        109,
        106,
        109,
        114,
        118,
        115,
        112,
        116,
        121,
        125,
        122,
        119,
        123,
        128,
        132,
        130,
        128,
        131,
        135,
        138,
        136,
        134,
    ]
    bull_bars = _bars_from_closes([float(x) for x in bull_closes], now=now)
    bull_rep = analyzer.analyze("BTCUSDT", Timeframe.H1, bull_bars, sensitivity=2, as_of=now)
    assert bull_rep.current_trend in (
        TrendClassification.STRONG_BULLISH,
        TrendClassification.BULLISH,
        TrendClassification.WEAK_BULLISH,
    )
    assert any(s.structure_label == "HH" and s.confirmed for s in bull_rep.swing_points)
    assert any(b.direction == SignalDirection.LONG for b in bull_rep.bos_events)

    # Bearish zigzag: falling highs and falling lows -> LH/LL + bearish BOS
    bear_closes = [float(200 - (x - 100)) for x in bull_closes]
    bear_bars = _bars_from_closes(bear_closes, now=now)
    bear_rep = analyzer.analyze("BTCUSDT", Timeframe.H1, bear_bars, sensitivity=2, as_of=now)
    assert bear_rep.current_trend in (
        TrendClassification.STRONG_BEARISH,
        TrendClassification.BEARISH,
        TrendClassification.WEAK_BEARISH,
    )
    assert any(s.structure_label == "LL" and s.confirmed for s in bear_rep.swing_points)
    assert any(b.direction == SignalDirection.SHORT for b in bear_rep.bos_events)

    # Bullish trend followed by sharp break below last HL -> CHoCH
    choch_closes = [float(x) for x in bull_closes[:20]] + [117.0, 114.0, 110.0, 107.0, 105.0]
    choch_bars = _bars_from_closes(choch_closes, now=now)
    choch_rep = analyzer.analyze("BTCUSDT", Timeframe.H1, choch_bars, sensitivity=2, as_of=now)
    assert any(c.direction == SignalDirection.SHORT for c in choch_rep.choch_events)


@pytest.mark.unit
def test_sideways_range_and_false_breakout() -> None:
    now = datetime.now(tz=UTC)
    analyzer = AdvancedMarketStructureAnalyzer()

    # Sideways oscillation between ~98 and ~104, with wick false breakout at index 22
    side_closes = [
        100,
        102,
        104,
        102,
        99,
        98,
        100,
        103,
        104,
        101,
        98,
        99,
        102,
        104,
        102,
        99,
        98,
        101,
        103,
        104,
        101,
        99,
        102,
        100,
        99,
        101,
        102,
        100,
    ]
    bars = _bars_from_closes(
        [float(x) for x in side_closes],
        now=now,
        wick_spikes={len(side_closes) - 1: (8.0, 0.0)},  # wick pokes above range, closes inside
    )
    rep = analyzer.analyze("BTCUSDT", Timeframe.H1, bars, sensitivity=2, as_of=now)
    assert rep.current_trend in (
        TrendClassification.SIDEWAYS_RANGING,
        TrendClassification.UNCERTAIN,
    )
    assert rep.range_zone is not None
    assert rep.range_zone.range_high > rep.range_zone.range_low
    assert rep.range_zone.failed_breakouts >= 1


@pytest.mark.unit
def test_no_lookahead_incomplete_candles_missing_data_and_mtf() -> None:
    now = datetime.now(tz=UTC)
    analyzer = AdvancedMarketStructureAnalyzer()

    with pytest.raises(AnalysisError):
        analyzer.analyze("BTCUSDT", Timeframe.H1, [], as_of=now)

    # Multi-timeframe support (15m and 4h)
    closes = [100.0 + i * 0.8 + (2.0 if i % 4 == 0 else -1.0) for i in range(32)]
    bars_15m = _bars_from_closes(closes, timeframe=Timeframe.M15, now=now)
    bars_4h = _bars_from_closes(closes, timeframe=Timeframe.H4, now=now)
    assert (
        analyzer.analyze("BTCUSDT", Timeframe.M15, bars_15m, as_of=now).timeframe == Timeframe.M15
    )
    assert analyzer.analyze("BTCUSDT", Timeframe.H4, bars_4h, as_of=now).timeframe == Timeframe.H4

    # Incomplete future candle is excluded with warning
    bars_with_incomplete = [
        *bars_15m,
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.M15,
            timestamp=now - timedelta(minutes=2),  # incomplete at `now`
            open=125.0,
            high=135.0,
            low=120.0,
            close=134.0,
            volume=500.0,
            provider="test",
        ),
    ]
    inc_rep = analyzer.analyze("BTCUSDT", Timeframe.M15, bars_with_incomplete, as_of=now)
    assert inc_rep.bars_analyzed == len(bars_15m)
    assert inc_rep.data_quality_warnings

    # No-lookahead test: prefix analysis at cutoff must match historical BOS events <= cutoff
    cutoff_idx = 22
    prefix_rep = analyzer.analyze("BTCUSDT", Timeframe.M15, bars_15m[:cutoff_idx], as_of=now)
    full_rep = analyzer.analyze("BTCUSDT", Timeframe.M15, bars_15m, as_of=now)
    cutoff_ts = bars_15m[cutoff_idx - 1].timestamp
    prefix_bos_ts = [(b.break_timestamp, b.direction) for b in prefix_rep.bos_events]
    full_bos_before_cutoff = [
        (b.break_timestamp, b.direction)
        for b in full_rep.bos_events
        if b.break_timestamp <= cutoff_ts
    ]
    assert prefix_bos_ts == full_bos_before_cutoff
