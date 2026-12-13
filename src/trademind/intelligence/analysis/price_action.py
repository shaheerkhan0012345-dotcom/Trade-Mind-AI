"""Price action, swing structure, candlestick patterns, and chart formations."""

from __future__ import annotations

from trademind.core.models import MarketRegime, OHLCVBar, SignalDirection
from trademind.intelligence.analysis.schemas import (
    CandlestickPatternHit,
    PriceActionAnalysis,
    SwingPoint,
)


def detect_swings(bars: list[OHLCVBar], left_right: int = 2) -> list[SwingPoint]:
    """Detect pivot swing highs and lows using causal k-bar confirmation."""
    swings: list[SwingPoint] = []
    if len(bars) < (2 * left_right + 1):
        return swings

    for i in range(left_right, len(bars) - left_right):
        window = bars[i - left_right : i + left_right + 1]
        cur = bars[i]
        if cur.high == max(b.high for b in window) and all(
            cur.high > bars[j].high for j in range(i - left_right, i + left_right + 1) if j != i
        ):
            swings.append(SwingPoint(index=i, timestamp=cur.timestamp, price=cur.high, kind="high"))
        if cur.low == min(b.low for b in window) and all(
            cur.low < bars[j].low for j in range(i - left_right, i + left_right + 1) if j != i
        ):
            swings.append(SwingPoint(index=i, timestamp=cur.timestamp, price=cur.low, kind="low"))
    return swings


def _cluster_levels(levels: list[float], tolerance_pct: float = 0.004) -> list[float]:
    if not levels:
        return []
    sorted_vals = sorted(levels)
    clusters: list[list[float]] = [[sorted_vals[0]]]
    for val in sorted_vals[1:]:
        ref = clusters[-1][0]
        if ref > 0 and abs(val - ref) / ref <= tolerance_pct:
            clusters[-1].append(val)
        else:
            clusters.append([val])
    return [round(sum(c) / len(c), 6) for c in clusters]


def detect_candlestick_patterns(bars: list[OHLCVBar]) -> list[CandlestickPatternHit]:
    """Detect deterministic candlestick patterns on recent closed bars."""
    hits: list[CandlestickPatternHit] = []
    if not bars:
        return hits

    # Inspect last 5 bars for recent actionable patterns
    start_idx = max(1, len(bars) - 5)
    for i in range(start_idx, len(bars)):
        cur = bars[i]
        prev = bars[i - 1]
        total_range = cur.high - cur.low
        if total_range <= 0:
            continue
        body = abs(cur.close - cur.open)
        upper_wick = cur.high - max(cur.open, cur.close)
        lower_wick = min(cur.open, cur.close) - cur.low

        if body / total_range <= 0.1:
            hits.append(
                CandlestickPatternHit(
                    name="Doji",
                    direction=SignalDirection.NEUTRAL,
                    index=i,
                    timestamp=cur.timestamp,
                    description="Indecision candle with tiny real body.",
                )
            )
        if lower_wick >= 2.0 * max(body, 1e-9) and upper_wick <= 0.25 * total_range:
            hits.append(
                CandlestickPatternHit(
                    name="Hammer / Bullish Pin Bar",
                    direction=SignalDirection.LONG,
                    index=i,
                    timestamp=cur.timestamp,
                    description="Long lower rejection wick absorbing selling pressure.",
                )
            )
        if upper_wick >= 2.0 * max(body, 1e-9) and lower_wick <= 0.25 * total_range:
            hits.append(
                CandlestickPatternHit(
                    name="Shooting Star / Bearish Pin Bar",
                    direction=SignalDirection.SHORT,
                    index=i,
                    timestamp=cur.timestamp,
                    description="Long upper rejection wick rejecting higher prices.",
                )
            )
        if (
            prev.close < prev.open
            and cur.close > cur.open
            and cur.open <= prev.close
            and cur.close >= prev.open
        ):
            hits.append(
                CandlestickPatternHit(
                    name="Bullish Engulfing",
                    direction=SignalDirection.LONG,
                    index=i,
                    timestamp=cur.timestamp,
                    description="Bullish candle completely engulfs prior bearish body.",
                )
            )
        if (
            prev.close > prev.open
            and cur.close < cur.open
            and cur.open >= prev.close
            and cur.close <= prev.open
        ):
            hits.append(
                CandlestickPatternHit(
                    name="Bearish Engulfing",
                    direction=SignalDirection.SHORT,
                    index=i,
                    timestamp=cur.timestamp,
                    description="Bearish candle completely engulfs prior bullish body.",
                )
            )
        if cur.high <= prev.high and cur.low >= prev.low:
            hits.append(
                CandlestickPatternHit(
                    name="Inside Bar",
                    direction=SignalDirection.NEUTRAL,
                    index=i,
                    timestamp=cur.timestamp,
                    description="Volatility contraction bar contained inside prior range.",
                )
            )
    return hits


def analyze_price_action(bars: list[OHLCVBar], *, swing_window: int = 2) -> PriceActionAnalysis:
    """Analyze market trend, HH/HL/LH/LL sequence, S/R, breakouts, and formations."""
    swings = detect_swings(bars, left_right=swing_window)
    highs = [s for s in swings if s.kind == "high"]
    lows = [s for s in swings if s.kind == "low"]

    structure_seq: list[str] = []
    for i in range(1, len(highs)):
        structure_seq.append("HH" if highs[i].price > highs[i - 1].price else "LH")
    for i in range(1, len(lows)):
        structure_seq.append("HL" if lows[i].price > lows[i - 1].price else "LL")

    latest_close = bars[-1].close
    support_levels = _cluster_levels([s.price for s in lows if s.price <= latest_close])
    resistance_levels = _cluster_levels([s.price for s in highs if s.price >= latest_close])

    hh_count = structure_seq.count("HH")
    hl_count = structure_seq.count("HL")
    lh_count = structure_seq.count("LH")
    ll_count = structure_seq.count("LL")

    if hh_count >= 1 and hl_count >= 1 and (hh_count + hl_count) > (lh_count + ll_count):
        trend = MarketRegime.TRENDING_UP
        bias = SignalDirection.LONG
    elif lh_count >= 1 and ll_count >= 1 and (lh_count + ll_count) > (hh_count + hl_count):
        trend = MarketRegime.TRENDING_DOWN
        bias = SignalDirection.SHORT
    else:
        trend = MarketRegime.RANGING
        bias = SignalDirection.NEUTRAL

    breakout = False
    breakdown = False
    retest = False
    prior_res = [s.price for s in highs[:-1]] if len(highs) > 1 else [s.price for s in highs]
    prior_sup = [s.price for s in lows[:-1]] if len(lows) > 1 else [s.price for s in lows]

    if prior_res and latest_close > max(prior_res):
        breakout = True
    if prior_sup and latest_close < min(prior_sup):
        breakdown = True

    if len(bars) >= 3 and prior_res:
        level = max(prior_res)
        if bars[-2].close > level and abs(bars[-1].low - level) / level <= 0.005:
            retest = True
    if len(bars) >= 3 and prior_sup and not retest:
        level = min(prior_sup)
        if bars[-2].close < level and abs(bars[-1].high - level) / level <= 0.005:
            retest = True

    consolidating = False
    if len(bars) >= 12:
        recent_range = max(b.high for b in bars[-6:]) - min(b.low for b in bars[-6:])
        prior_range = max(b.high for b in bars[-12:-6]) - min(b.low for b in bars[-12:-6])
        if prior_range > 0 and (recent_range / prior_range) < 0.65:
            consolidating = True

    formations: list[str] = []
    reversals: list[str] = []
    if len(highs) >= 2 and abs(highs[-1].price - highs[-2].price) / highs[-1].price <= 0.005:
        formations.append("Double Top Candidate")
        if latest_close < highs[-1].price * 0.99:
            reversals.append("Potential Double Top Rejection")
    if len(lows) >= 2 and abs(lows[-1].price - lows[-2].price) / lows[-1].price <= 0.005:
        formations.append("Double Bottom Candidate")
        if latest_close > lows[-1].price * 1.01:
            reversals.append("Potential Double Bottom Bounce")
    if consolidating:
        formations.append("Volatility Compression / Range Consolidation")

    return PriceActionAnalysis(
        trend=trend,
        direction_bias=bias,
        structure_sequence=structure_seq,
        support_levels=support_levels,
        resistance_levels=resistance_levels,
        breakout_detected=breakout,
        breakdown_detected=breakdown,
        retest_detected=retest,
        consolidating=consolidating,
        reversal_candidates=reversals,
        candlestick_patterns=detect_candlestick_patterns(bars),
        chart_formations=formations,
    )
