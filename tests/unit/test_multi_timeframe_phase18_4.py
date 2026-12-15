"""Phase 18.4 tests for MultiTimeframeConfluenceEngine (mocked OHLCV fixtures)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.models import AssetClass, OHLCVBar, SignalDirection, Timeframe
from trademind.intelligence.analysis import (
    MultiTimeframeConfluenceEngine,
    TimeframeRole,
)


def _zigzag_bars(
    timeframe: Timeframe,
    *,
    now: datetime,
    bullish: bool = True,
    age_hours: float = 0.0,
    include_incomplete: bool = False,
) -> list[OHLCVBar]:
    step = {
        Timeframe.M1: timedelta(minutes=1),
        Timeframe.M15: timedelta(minutes=15),
        Timeframe.H1: timedelta(hours=1),
        Timeframe.H4: timedelta(hours=4),
    }[timeframe]
    pattern = [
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
    closes = [float(x) if bullish else float(200 - (x - 100)) for x in pattern]
    ref = now - timedelta(hours=age_hours)
    bars: list[OHLCVBar] = []
    for i, c in enumerate(closes):
        ts = ref - step * (len(closes) - i + 1)
        bars.append(
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=timeframe,
                timestamp=ts,
                open=c - 0.3,
                high=c + 0.5,
                low=c - 0.5,
                close=c,
                volume=150.0 + i,
                provider="mock_fixture",
            )
        )
    if include_incomplete:
        bars.append(
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=timeframe,
                timestamp=now - timedelta(minutes=5),
                open=134.0,
                high=150.0,
                low=133.0,
                close=149.0,
                volume=500.0,
                provider="mock_fixture",
            )
        )
    return bars


@pytest.mark.unit
def test_aligned_mtf_confluence_and_non_double_counting() -> None:
    now = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
    engine = MultiTimeframeConfluenceEngine()

    rep = engine.analyze(
        "BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        bars_by_role={
            TimeframeRole.HIGHER: (Timeframe.H4, _zigzag_bars(Timeframe.H4, now=now, bullish=True)),
            TimeframeRole.MIDDLE: (Timeframe.H1, _zigzag_bars(Timeframe.H1, now=now, bullish=True)),
            TimeframeRole.LOWER: (
                Timeframe.M15,
                _zigzag_bars(Timeframe.M15, now=now, bullish=True),
            ),
        },
        as_of=now,
    )
    assert rep.overall_direction == SignalDirection.LONG
    assert rep.conflicts == []
    assert rep.agreements
    assert 0.0 < rep.confluence_score <= 1.0
    assert sum(rep.score_breakdown.values()) == pytest.approx(rep.confluence_score, abs=1e-3)
    assert "NOT a statistical probability" in rep.score_disclaimer


@pytest.mark.unit
def test_conflicting_timeframes_incomplete_stale_and_missing() -> None:
    now = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
    engine = MultiTimeframeConfluenceEngine()

    # 1. Bullish HTF vs Bearish LTF -> conflicts + NO_TRADE (NEUTRAL)
    conflict_rep = engine.analyze(
        "BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        bars_by_role={
            TimeframeRole.HIGHER: (Timeframe.H4, _zigzag_bars(Timeframe.H4, now=now, bullish=True)),
            TimeframeRole.MIDDLE: (Timeframe.H1, _zigzag_bars(Timeframe.H1, now=now, bullish=True)),
            TimeframeRole.LOWER: (
                Timeframe.M15,
                _zigzag_bars(Timeframe.M15, now=now, bullish=False),
            ),
        },
        as_of=now,
    )
    assert conflict_rep.overall_direction == SignalDirection.NEUTRAL
    assert any("Directional conflict" in c for c in conflict_rep.conflicts)
    assert "NO_TRADE" in conflict_rep.conclusion

    # 2. Incomplete HTF bar excluded + stale HTF flagged + missing LTF reported
    stale_htf = _zigzag_bars(
        Timeframe.H4, now=now, bullish=True, age_hours=48.0, include_incomplete=True
    )
    stale_rep = engine.analyze(
        "EUR/USD",
        asset_class=AssetClass.FOREX,
        bars_by_role={
            TimeframeRole.HIGHER: (Timeframe.H4, stale_htf),
            TimeframeRole.MIDDLE: (
                Timeframe.M1,
                _zigzag_bars(Timeframe.M1, now=now),
            ),  # unsupported 1m for FX
        },
        as_of=now,
    )
    assert stale_rep.overall_direction == SignalDirection.NEUTRAL
    assert stale_rep.timeframe_analyses[0].stale is True
    assert stale_rep.timeframe_analyses[0].bars_analyzed == 30  # incomplete bar excluded
    assert any("Missing lower" in m for m in stale_rep.missing_data)
    assert any("not listed as supported" in m for m in stale_rep.missing_data)
