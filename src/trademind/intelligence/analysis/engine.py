"""Multi-timeframe technical analysis engine with look-ahead bias prevention."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from trademind.core.exceptions import AnalysisError
from trademind.core.models import (
    IndicatorResult,
    MarketAnalysis,
    OHLCVBar,
    SignalDirection,
    Timeframe,
)
from trademind.intelligence.analysis.price_action import analyze_price_action
from trademind.intelligence.analysis.schemas import (
    DataQualityStatus,
    MomentumSummary,
    MultiTimeframeReport,
    OrderBookSnapshot,
    TechnicalAnalysisReport,
    TradeTick,
)
from trademind.intelligence.analysis.smc import analyze_smc
from trademind.intelligence.analysis.volume_orderflow import analyze_volume_orderflow
from trademind.intelligence.indicators.engine import IndicatorEngine

TIMEFRAME_DURATIONS: dict[Timeframe, timedelta] = {
    Timeframe.M1: timedelta(minutes=1),
    Timeframe.M5: timedelta(minutes=5),
    Timeframe.M15: timedelta(minutes=15),
    Timeframe.M30: timedelta(minutes=30),
    Timeframe.H1: timedelta(hours=1),
    Timeframe.H4: timedelta(hours=4),
    Timeframe.D1: timedelta(days=1),
    Timeframe.W1: timedelta(weeks=1),
}


def prepare_closed_bars(
    bars: list[OHLCVBar],
    timeframe: Timeframe,
    *,
    as_of: datetime | None = None,
) -> tuple[list[OHLCVBar], DataQualityStatus, list[str]]:
    """Filter incomplete/future candles (no look-ahead) and detect timeframe inconsistencies."""
    if not bars:
        raise AnalysisError("Cannot analyze empty OHLCV bar list.")

    notes: list[str] = []
    status = DataQualityStatus.VALID
    ref_time = as_of.astimezone(UTC) if as_of else datetime.now(tz=UTC)
    duration = TIMEFRAME_DURATIONS[timeframe]

    sorted_bars = sorted(bars, key=lambda b: b.timestamp)
    closed: list[OHLCVBar] = []
    filtered_count = 0

    for bar in sorted_bars:
        if bar.timeframe != timeframe:
            raise AnalysisError(
                "Bar timeframe does not match requested analysis timeframe.",
                context={"expected": timeframe.value, "got": bar.timeframe.value},
            )
        bar_ts = (
            bar.timestamp.astimezone(UTC)
            if bar.timestamp.tzinfo
            else bar.timestamp.replace(tzinfo=UTC)
        )
        if bar_ts + duration > ref_time:
            filtered_count += 1
            continue
        closed.append(bar)

    if filtered_count > 0:
        status = DataQualityStatus.INCOMPLETE_CANDLE_FILTERED
        notes.append(
            f"Filtered {filtered_count} incomplete/future candle(s) "
            f"closing after {ref_time.isoformat()}."
        )

    if not closed:
        raise AnalysisError(
            "No closed bars available at or before analysis timestamp.",
            context={"as_of": ref_time.isoformat(), "timeframe": timeframe.value},
        )

    # Check interval consistency across closed bars
    expected_sec = duration.total_seconds()
    inconsistent = 0
    for i in range(1, len(closed)):
        delta_sec = (closed[i].timestamp - closed[i - 1].timestamp).total_seconds()
        if delta_sec <= 0 or (
            delta_sec > expected_sec * 1.5 and timeframe not in (Timeframe.D1, Timeframe.W1)
        ):
            inconsistent += 1
    if inconsistent > 0:
        if status == DataQualityStatus.VALID:
            status = DataQualityStatus.INCONSISTENT_INTERVALS
        notes.append(
            f"Detected {inconsistent} inconsistent/gapped bar interval(s) "
            f"in {timeframe.value} series."
        )

    return closed, status, notes


class TechnicalAnalysisEngine:
    """Synthesizes indicators, price action, SMC, and volume/order flow into a structured report."""

    def __init__(self, indicator_engine: IndicatorEngine | None = None) -> None:
        self._indicators = indicator_engine or IndicatorEngine()

    def analyze_report(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        *,
        as_of: datetime | None = None,
        trades: list[TradeTick] | None = None,
        open_interest: float | None = None,
        order_book: OrderBookSnapshot | None = None,
        liquidation_24h_usd: float | None = None,
    ) -> TechnicalAnalysisReport:
        """Run full causal technical analysis on closed bars up to `as_of`."""
        ref_time = as_of.astimezone(UTC) if as_of else datetime.now(tz=UTC)
        closed_bars, quality_status, quality_notes = prepare_closed_bars(
            bars, timeframe, as_of=ref_time
        )

        ind_result = self._indicators.compute(closed_bars)
        readings = ind_result.values
        pa = analyze_price_action(closed_bars)
        smc = analyze_smc(closed_bars)
        vol = analyze_volume_orderflow(
            closed_bars,
            trades=trades,
            open_interest=open_interest,
            order_book=order_book,
            liquidation_24h_usd=liquidation_24h_usd,
        )

        # Momentum summary
        rsi_val = readings.get("rsi_14")
        macd_hist = readings.get("macd_hist")
        stoch_k = readings.get("stoch_k")
        roc_12 = readings.get("roc_12")

        mom_score = 0
        if rsi_val is not None:
            mom_score += 1 if rsi_val > 55 else (-1 if rsi_val < 45 else 0)
        if macd_hist is not None:
            mom_score += 1 if macd_hist > 0 else (-1 if macd_hist < 0 else 0)
        if roc_12 is not None:
            mom_score += 1 if roc_12 > 0 else (-1 if roc_12 < 0 else 0)
        mom_bias = (
            SignalDirection.LONG
            if mom_score > 0
            else (SignalDirection.SHORT if mom_score < 0 else SignalDirection.NEUTRAL)
        )
        momentum = MomentumSummary(
            rsi_14=rsi_val,
            macd_hist=macd_hist,
            stoch_k=stoch_k,
            roc_12=roc_12,
            bias=mom_bias,
        )

        bullish_evidence: list[str] = []
        bearish_evidence: list[str] = []
        uncertainty: list[str] = []

        if pa.direction_bias == SignalDirection.LONG:
            bullish_evidence.append(
                f"Market structure shows {pa.trend.value} ({','.join(pa.structure_sequence[-4:])})."
            )
        elif pa.direction_bias == SignalDirection.SHORT:
            bearish_evidence.append(
                f"Market structure shows {pa.trend.value} ({','.join(pa.structure_sequence[-4:])})."
            )
        else:
            uncertainty.append(
                "Price action structure is ranging or lacks clear HH/HL vs LH/LL dominance."
            )

        if readings.get("supertrend_dir") == 1.0:
            bullish_evidence.append("Supertrend is bullish.")
        elif readings.get("supertrend_dir") == -1.0:
            bearish_evidence.append("Supertrend is bearish.")

        if mom_bias == SignalDirection.LONG:
            bullish_evidence.append("Momentum indicators (RSI/MACD/ROC) lean bullish.")
        elif mom_bias == SignalDirection.SHORT:
            bearish_evidence.append("Momentum indicators (RSI/MACD/ROC) lean bearish.")

        if pa.breakout_detected:
            bullish_evidence.append("Price closed above prior swing resistance (breakout).")
        if pa.breakdown_detected:
            bearish_evidence.append("Price closed below prior swing support (breakdown).")
        if vol.volume_spike:
            (
                bullish_evidence
                if closed_bars[-1].close >= closed_bars[-1].open
                else bearish_evidence
            ).append(f"Volume spike detected ({vol.relative_volume:.2f}x 20-bar average).")
        if vol.price_vs_vwap == "above":
            bullish_evidence.append("Price is trading above session VWAP.")
        elif vol.price_vs_vwap == "below":
            bearish_evidence.append("Price is trading below session VWAP.")

        if len(closed_bars) < 52:
            uncertainty.append(
                f"Only {len(closed_bars)} closed bars available; long-lookback indicators "
                "(e.g., Ichimoku Senkou B) are incomplete."
            )
        if bullish_evidence and bearish_evidence:
            uncertainty.append(
                "Conflicting bullish and bearish signals present across structure and momentum."
            )

        liquidity_obs = [
            f"{ev.kind} at {ev.level:.4f} ({ev.timestamp.isoformat()})"
            for ev in smc.liquidity_events
        ]
        if smc.dealing_range is not None:
            liquidity_obs.append(
                f"Dealing range [{smc.dealing_range.low:.4f}, {smc.dealing_range.high:.4f}], "
                f"current zone: {smc.dealing_range.current_zone}"
            )

        data_limitations = quality_notes + [
            f"Unavailable order-flow metric: {m}" for m in vol.unavailable_metrics
        ]

        return TechnicalAnalysisReport(
            symbol=symbol,
            timeframe=timeframe,
            analyzed_at=ref_time,
            bars_analyzed=len(closed_bars),
            data_quality=quality_status,
            trend=pa.trend,
            market_structure=pa,
            smc=smc,
            indicator_readings=readings,
            support_resistance={
                "support": pa.support_levels,
                "resistance": pa.resistance_levels,
            },
            momentum=momentum,
            volume=vol,
            liquidity_observations=liquidity_obs,
            bullish_evidence=bullish_evidence,
            bearish_evidence=bearish_evidence,
            uncertainty=uncertainty,
            data_limitations=data_limitations,
        )

    def analyze(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        indicators: list[IndicatorResult] | None = None,
    ) -> MarketAnalysis:
        """MarketAnalyzer Protocol implementation returning core MarketAnalysis."""
        _ = indicators
        report = self.analyze_report(symbol, timeframe, bars)
        return report.to_market_analysis()

    def analyze_multi_timeframe(
        self,
        symbol: str,
        bars_by_timeframe: dict[Timeframe, list[OHLCVBar]],
        *,
        as_of: datetime | None = None,
    ) -> MultiTimeframeReport:
        """Analyze multiple timeframes and synthesize alignment bias."""
        if not bars_by_timeframe:
            raise AnalysisError("bars_by_timeframe cannot be empty.")

        ref_time = as_of.astimezone(UTC) if as_of else datetime.now(tz=UTC)
        reports: dict[Timeframe, TechnicalAnalysisReport] = {}
        for tf, tf_bars in bars_by_timeframe.items():
            reports[tf] = self.analyze_report(symbol, tf, tf_bars, as_of=ref_time)

        biases = [r.market_structure.direction_bias for r in reports.values()]
        long_ct = biases.count(SignalDirection.LONG)
        short_ct = biases.count(SignalDirection.SHORT)
        if long_ct > short_ct and long_ct >= len(biases) / 2:
            alignment = SignalDirection.LONG
        elif short_ct > long_ct and short_ct >= len(biases) / 2:
            alignment = SignalDirection.SHORT
        else:
            alignment = SignalDirection.NEUTRAL

        notes = [
            f"{tf.value}: trend={rep.trend.value}, bias={rep.market_structure.direction_bias.value}"
            for tf, rep in reports.items()
        ]
        return MultiTimeframeReport(
            symbol=symbol,
            analyzed_at=ref_time,
            timeframe_reports=reports,
            alignment_bias=alignment,
            alignment_notes=notes,
        )
