"""Phase 18.2 tests for LiquiditySRAnalyzer (liquidity, sweeps, S/R zones, volume, gaps)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.analysis import LiquiditySRAnalyzer


def _make_bars(
    closes: list[float],
    *,
    timeframe: Timeframe = Timeframe.H1,
    now: datetime,
    volumes: list[float] | None = None,
    wick_spikes: dict[int, tuple[float, float]] | None = None,
    gap_at: dict[int, float] | None = None,
) -> list[OHLCVBar]:
    step = {
        Timeframe.M15: timedelta(minutes=15),
        Timeframe.H1: timedelta(hours=1),
        Timeframe.H4: timedelta(hours=4),
    }.get(timeframe, timedelta(hours=1))
    spikes = wick_spikes or {}
    gaps = gap_at or {}
    bars: list[OHLCVBar] = []
    for i, c in enumerate(closes):
        ts = now - step * (len(closes) - i + 1)
        hi_sp, lo_sp = spikes.get(i, (0.0, 0.0))
        open_px = c - 0.3 + gaps.get(i, 0.0)
        bars.append(
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=timeframe,
                timestamp=ts,
                open=open_px,
                high=max(open_px, c) + 0.5 + hi_sp,
                low=min(open_px, c) - 0.5 - lo_sp,
                close=c,
                volume=volumes[i] if volumes is not None else 100.0 + i,
                provider="test",
            )
        )
    return bars


@pytest.mark.unit
def test_equal_highs_lows_pdh_pdl_sweeps_and_role_reversal() -> None:
    now = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
    analyzer = LiquiditySRAnalyzer()

    # Pattern with equal highs near 105.5, equal lows near 97.5, and a sweep + reversal at the end
    closes = [
        100,
        102,
        105,
        102,
        99,
        98,
        100,
        103,
        105,
        102,
        98,
        100,
        103,
        105,
        102,
        99,
        98,
        101,
        103,
        101,
        100,
        102,
        103,
        104,
        103,
        102,
    ]
    # Bar 24 (index 24) sweeps above 105.5 with wick (+3.0 -> 106.5) and closes at 103 < 105.5
    bars = _make_bars(
        [float(x) for x in closes],
        now=now,
        wick_spikes={24: (3.0, 0.0)},
    )
    rep = analyzer.analyze("BTCUSDT", Timeframe.H1, bars, asset_class=AssetClass.CRYPTO, as_of=now)

    kinds = {lvl.kind for lvl in rep.liquidity_levels}
    assert "equal_highs" in kinds
    assert "equal_lows" in kinds
    assert "previous_day_high" in kinds
    assert "previous_day_low" in kinds
    assert "session_high" in kinds
    assert any(sw.kind == "buy_side_sweep" and sw.reclaimed_level for sw in rep.sweep_events)
    assert rep.resistance_zones or rep.support_zones
    assert rep.volume_report.volume_available is True
    assert rep.volume_report.volume_type == "exchange_volume"

    # Role reversal: price breaks above 105.5 resistance -> prior high becomes broken support
    breakout_bars = _make_bars(
        [float(x) for x in closes] + [107.0, 109.0, 110.0],
        now=now,
    )
    bo_rep = analyzer.analyze("BTCUSDT", Timeframe.H1, breakout_bars, as_of=now)
    assert any(z.role_reversal and z.broken for z in bo_rep.support_zones)


@pytest.mark.unit
def test_volume_absence_tick_volume_price_gaps_and_mtf() -> None:
    now = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
    analyzer = LiquiditySRAnalyzer()
    closes = [100.0 + (i % 5) for i in range(28)]

    # 1. Zero volume -> volume_available=False, never fabricated
    zero_vol_bars = _make_bars(closes, now=now, volumes=[0.0] * len(closes))
    rep_zero = analyzer.analyze("BTCUSDT", Timeframe.H1, zero_vol_bars, as_of=now)
    assert rep_zero.volume_report.volume_available is False
    assert rep_zero.volume_report.volume_type == "unavailable"
    assert any("Volume unavailable" in w for w in rep_zero.data_quality_warnings)

    # 2. Forex -> tick_or_proxy_volume + price gap warning
    gap_bars = _make_bars(closes, timeframe=Timeframe.H4, now=now, gap_at={15: 3.0})
    rep_fx = analyzer.analyze(
        "EUR/USD", Timeframe.H4, gap_bars, asset_class=AssetClass.FOREX, as_of=now
    )
    assert rep_fx.volume_report.volume_type == "tick_or_proxy_volume"
    assert any("Price gap detected" in w for w in rep_fx.data_quality_warnings)

    # 3. 15m timeframe support
    bars_15m = _make_bars(closes, timeframe=Timeframe.M15, now=now)
    assert (
        analyzer.analyze("BTCUSDT", Timeframe.M15, bars_15m, as_of=now).timeframe == Timeframe.M15
    )
