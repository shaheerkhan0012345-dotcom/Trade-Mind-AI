"""Rule-based Smart Money Concepts (SMC) detection with explicit limitations."""

from __future__ import annotations

from trademind.core.models import OHLCVBar, SignalDirection
from trademind.intelligence.analysis.price_action import detect_swings
from trademind.intelligence.analysis.schemas import (
    DealingRange,
    FairValueGap,
    LiquidityEvent,
    OrderBlock,
    SMCAnalysis,
)

_SMC_LIMITATIONS = [
    "SMC zones (Order Blocks, FVGs, BOS/CHoCH) are heuristic abstractions, "
    "not direct institutional order-book proof.",
    "Swing-window selection (k-bar pivot) introduces structural subjectivity across timeframes.",
    "Unmitigated zones do not guarantee price reaction, especially during Tier-1 macro releases.",
]


def analyze_smc(bars: list[OHLCVBar], *, swing_window: int = 2) -> SMCAnalysis:
    """Detect BOS, CHoCH, MSS, Order Blocks, FVGs, Liquidity Sweeps, EQH/EQL, and Dealing Range."""
    swings = detect_swings(bars, left_right=swing_window)
    highs = [s for s in swings if s.kind == "high"]
    lows = [s for s in swings if s.kind == "low"]

    bos_events: list[str] = []
    choch_events: list[str] = []
    mss_events: list[str] = []
    liquidity_events: list[LiquidityEvent] = []
    fvgs: list[FairValueGap] = []
    order_blocks: list[OrderBlock] = []

    latest_close = bars[-1].close
    latest_ts = bars[-1].timestamp

    # 1. Fair Value Gaps (3-candle inequality)
    for i in range(2, len(bars)):
        c1, c3 = bars[i - 2], bars[i]
        if c3.low > c1.high:
            mitigated = any(bars[j].low <= c1.high for j in range(i + 1, len(bars)))
            fvgs.append(
                FairValueGap(
                    direction=SignalDirection.LONG,
                    lower=c1.high,
                    upper=c3.low,
                    index=i,
                    timestamp=c3.timestamp,
                    mitigated=mitigated,
                )
            )
        elif c3.high < c1.low:
            mitigated = any(bars[j].high >= c1.low for j in range(i + 1, len(bars)))
            fvgs.append(
                FairValueGap(
                    direction=SignalDirection.SHORT,
                    lower=c3.high,
                    upper=c1.low,
                    index=i,
                    timestamp=c3.timestamp,
                    mitigated=mitigated,
                )
            )

    # 2. Equal Highs / Equal Lows & Liquidity Sweeps
    for i in range(1, len(highs)):
        prev_h, cur_h = highs[i - 1], highs[i]
        if prev_h.price > 0 and abs(cur_h.price - prev_h.price) / prev_h.price <= 0.002:
            liquidity_events.append(
                LiquidityEvent(kind="equal_highs", level=cur_h.price, timestamp=cur_h.timestamp)
            )
    for i in range(1, len(lows)):
        prev_l, cur_l = lows[i - 1], lows[i]
        if prev_l.price > 0 and abs(cur_l.price - prev_l.price) / prev_l.price <= 0.002:
            liquidity_events.append(
                LiquidityEvent(kind="equal_lows", level=cur_l.price, timestamp=cur_l.timestamp)
            )

    if highs and len(bars) >= 2:
        ref_high = highs[-1].price
        if bars[-1].high > ref_high and bars[-1].close < ref_high:
            liquidity_events.append(
                LiquidityEvent(kind="buy_side_sweep", level=ref_high, timestamp=latest_ts)
            )
    if lows and len(bars) >= 2:
        ref_low = lows[-1].price
        if bars[-1].low < ref_low and bars[-1].close > ref_low:
            liquidity_events.append(
                LiquidityEvent(kind="sell_side_sweep", level=ref_low, timestamp=latest_ts)
            )

    # 3. BOS, CHoCH, MSS & Order Blocks
    if len(highs) >= 2 and latest_close > highs[-1].price:
        if highs[-1].price >= highs[-2].price:
            bos_events.append(f"Bullish BOS above {highs[-1].price:.4f}")
        else:
            choch_events.append(f"Bullish CHoCH above {highs[-1].price:.4f}")
            mss_events.append(f"Bullish MSS confirmed at {latest_close:.4f}")
        # Nearest prior bearish candle before the breakout leg
        for idx in range(len(bars) - 2, max(-1, highs[-1].index - 5), -1):
            if bars[idx].close < bars[idx].open:
                order_blocks.append(
                    OrderBlock(
                        direction=SignalDirection.LONG,
                        lower=bars[idx].low,
                        upper=bars[idx].high,
                        index=idx,
                        timestamp=bars[idx].timestamp,
                    )
                )
                break

    if len(lows) >= 2 and latest_close < lows[-1].price:
        if lows[-1].price <= lows[-2].price:
            bos_events.append(f"Bearish BOS below {lows[-1].price:.4f}")
        else:
            choch_events.append(f"Bearish CHoCH below {lows[-1].price:.4f}")
            mss_events.append(f"Bearish MSS confirmed at {latest_close:.4f}")
        for idx in range(len(bars) - 2, max(-1, lows[-1].index - 5), -1):
            if bars[idx].close > bars[idx].open:
                order_blocks.append(
                    OrderBlock(
                        direction=SignalDirection.SHORT,
                        lower=bars[idx].low,
                        upper=bars[idx].high,
                        index=idx,
                        timestamp=bars[idx].timestamp,
                    )
                )
                break

    # 4. Dealing Range & Premium / Discount Zones
    dealing_range: DealingRange | None = None
    if highs and lows:
        range_high = max(s.price for s in highs[-3:])
        range_low = min(s.price for s in lows[-3:])
        if range_high > range_low:
            eq = (range_high + range_low) / 2.0
            tol = (range_high - range_low) * 0.05
            if latest_close > eq + tol:
                zone = "premium"
            elif latest_close < eq - tol:
                zone = "discount"
            else:
                zone = "equilibrium"
            dealing_range = DealingRange(
                high=range_high,
                low=range_low,
                equilibrium=round(eq, 6),
                current_zone=zone,
            )

    return SMCAnalysis(
        bos_events=bos_events,
        choch_events=choch_events,
        mss_events=mss_events,
        order_blocks=order_blocks[-5:],
        fair_value_gaps=fvgs[-10:],
        liquidity_events=liquidity_events[-10:],
        dealing_range=dealing_range,
        subjectivity_and_limitations=list(_SMC_LIMITATIONS),
    )
