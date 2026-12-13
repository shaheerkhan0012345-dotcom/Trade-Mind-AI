"""Unit tests for Price Action, SMC, Volume/Order Flow, Look-Ahead Guards, and MTF."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.interfaces import MarketAnalyzer
from trademind.core.models import MarketRegime, OHLCVBar, SignalDirection, Timeframe
from trademind.intelligence.analysis import (
    DataQualityStatus,
    OrderBookSnapshot,
    TechnicalAnalysisEngine,
    TradeTick,
    prepare_closed_bars,
)


def _uptrend_bars(count: int = 35, *, timeframe: Timeframe = Timeframe.H1) -> list[OHLCVBar]:
    base_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    step_td = timedelta(minutes=30) if timeframe == Timeframe.M30 else timedelta(hours=1)
    # Construct clear HH/HL swings
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    bars: list[OHLCVBar] = []
    for i in range(count):
        base = 100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0
        open_p = base
        close_p = base + (1.4 if i % 5 != 3 else -0.8)
        # Create an explicit bullish FVG on bar 20
        if i == 20:
            open_p = bars[-1].high + 1.5
            close_p = open_p + 2.5
        high_p = max(open_p, close_p) + 0.6
        low_p = min(open_p, close_p) - 0.5
        bars.append(
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=timeframe,
                timestamp=base_ts + step_td * i,
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=5000.0 if i == count - 1 else 1200.0,
            )
        )
    return bars


@pytest.mark.unit
def test_look_ahead_prevention_and_interval_consistency() -> None:
    bars = _uptrend_bars(10, timeframe=Timeframe.H1)
    # Set as_of right after bar 8 closes (so bar 9 is incomplete/future)
    as_of = bars[8].timestamp + timedelta(hours=1)
    closed, status, notes = prepare_closed_bars(bars, Timeframe.H1, as_of=as_of)
    assert len(closed) == 9
    assert status == DataQualityStatus.INCOMPLETE_CANDLE_FILTERED
    assert any("incomplete/future" in n for n in notes)

    # Gap detection
    gapped = [bars[0], bars[1], bars[5], bars[6]]
    _, gap_status, gap_notes = prepare_closed_bars(
        gapped, Timeframe.H1, as_of=gapped[-1].timestamp + timedelta(hours=2)
    )
    assert gap_status == DataQualityStatus.INCONSISTENT_INTERVALS
    assert any("inconsistent" in n for n in gap_notes)


@pytest.mark.unit
def test_technical_analysis_engine_full_report_and_no_fabrication() -> None:
    bars = _uptrend_bars(35, timeframe=Timeframe.M30)
    as_of = bars[-1].timestamp + timedelta(minutes=30)
    engine = TechnicalAnalysisEngine()
    assert isinstance(engine, MarketAnalyzer)

    # Without order-flow feeds -> unavailable_metrics must be explicitly listed
    report = engine.analyze_report("BTCUSDT", Timeframe.M30, bars, as_of=as_of)
    assert report.trend in (MarketRegime.TRENDING_UP, MarketRegime.RANGING)
    assert report.volume.volume_spike is True
    assert report.volume.poc_price is not None
    assert report.volume.volume_delta is None
    assert report.volume.open_interest is None
    assert any("volume_delta" in m for m in report.volume.unavailable_metrics)
    assert len(report.smc.subjectivity_and_limitations) >= 2
    assert len(report.data_limitations) >= 1

    # Convert to core MarketAnalysis contract
    core_analysis = report.to_market_analysis()
    assert core_analysis.symbol == "BTCUSDT"
    assert core_analysis.timeframe == Timeframe.M30

    # With order-flow feeds provided -> metrics populated cleanly
    enriched = engine.analyze_report(
        "BTCUSDT",
        Timeframe.M30,
        bars,
        as_of=as_of,
        trades=[
            TradeTick(price=110.0, size=12.0, is_buyer_maker=False),
            TradeTick(price=110.0, size=4.0, is_buyer_maker=True),
        ],
        open_interest=85000.0,
        order_book=OrderBookSnapshot(
            bid_depth_total=500.0, ask_depth_total=300.0, imbalance_ratio=0.25
        ),
        liquidation_24h_usd=1_200_000.0,
    )
    assert enriched.volume.volume_delta == 8.0
    assert enriched.volume.open_interest == 85000.0
    assert enriched.volume.order_book_imbalance == 0.25
    assert enriched.volume.unavailable_metrics == []


@pytest.mark.unit
def test_multi_timeframe_analysis_alignment() -> None:
    bars_30m = _uptrend_bars(30, timeframe=Timeframe.M30)
    bars_1h = _uptrend_bars(30, timeframe=Timeframe.H1)
    as_of = max(bars_30m[-1].timestamp, bars_1h[-1].timestamp) + timedelta(hours=2)

    engine = TechnicalAnalysisEngine()
    mtf = engine.analyze_multi_timeframe(
        "BTCUSDT",
        {Timeframe.M30: bars_30m, Timeframe.H1: bars_1h},
        as_of=as_of,
    )
    assert Timeframe.M30 in mtf.timeframe_reports
    assert Timeframe.H1 in mtf.timeframe_reports
    assert mtf.alignment_bias in (
        SignalDirection.LONG,
        SignalDirection.SHORT,
        SignalDirection.NEUTRAL,
    )
    assert len(mtf.alignment_notes) == 2
