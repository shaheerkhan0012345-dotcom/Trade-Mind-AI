"""Volume and Order Flow analyzer that never fabricates unavailable feeds."""

from __future__ import annotations

from trademind.core.models import OHLCVBar
from trademind.intelligence.analysis.schemas import (
    OrderBookSnapshot,
    TradeTick,
    VolumeOrderFlowAnalysis,
)
from trademind.intelligence.indicators.moving_averages import vwap


def _compute_volume_profile(
    bars: list[OHLCVBar], bins: int = 20
) -> tuple[float | None, float | None, float | None]:
    """Estimate POC and 70% Value Area from OHLCV typical prices and volumes."""
    if not bars:
        return None, None, None
    total_vol = sum(b.volume for b in bars)
    if total_vol <= 0:
        return None, None, None

    low_min = min(b.low for b in bars)
    high_max = max(b.high for b in bars)
    if high_max <= low_min:
        return round(low_min, 6), round(low_min, 6), round(high_max, 6)

    step = (high_max - low_min) / bins
    hist = [0.0] * bins
    for bar in bars:
        tp = (bar.high + bar.low + bar.close) / 3.0
        idx = min(bins - 1, max(0, int((tp - low_min) / step)))
        hist[idx] += bar.volume

    poc_idx = max(range(bins), key=lambda i: hist[i])
    poc_price = low_min + (poc_idx + 0.5) * step

    # Expand outward from POC until >= 70% of total volume is captured
    target = total_vol * 0.70
    captured = hist[poc_idx]
    lo_idx = poc_idx
    hi_idx = poc_idx
    while captured < target and (lo_idx > 0 or hi_idx < bins - 1):
        left_vol = hist[lo_idx - 1] if lo_idx > 0 else -1.0
        right_vol = hist[hi_idx + 1] if hi_idx < bins - 1 else -1.0
        if right_vol >= left_vol and hi_idx < bins - 1:
            hi_idx += 1
            captured += hist[hi_idx]
        elif lo_idx > 0:
            lo_idx -= 1
            captured += hist[lo_idx]
        else:
            break

    val = low_min + lo_idx * step
    vah = low_min + (hi_idx + 1) * step
    return round(poc_price, 6), round(val, 6), round(vah, 6)


def analyze_volume_orderflow(
    bars: list[OHLCVBar],
    *,
    trades: list[TradeTick] | None = None,
    open_interest: float | None = None,
    order_book: OrderBookSnapshot | None = None,
    liquidation_24h_usd: float | None = None,
    spike_threshold: float = 1.8,
) -> VolumeOrderFlowAnalysis:
    """Analyze OHLCV volume, profile, VWAP, and optional order-flow feeds."""
    unavailable: list[str] = []
    volumes = [b.volume for b in bars]
    latest_vol = volumes[-1] if volumes else 0.0
    avg_vol = (sum(volumes[-20:]) / min(len(volumes), 20)) if volumes else 0.0
    rel_vol = (latest_vol / avg_vol) if avg_vol > 0 else 0.0

    poc, val, vah = _compute_volume_profile(bars)
    if poc is None:
        unavailable.append("volume_profile (no positive volume data)")

    vwap_series = vwap(bars)
    latest_vwap = vwap_series[-1] if vwap_series else None
    if latest_vwap is not None and bars:
        price_vs_vwap = "above" if bars[-1].close >= latest_vwap else "below"
    else:
        price_vs_vwap = "unavailable"
        unavailable.append("vwap")

    volume_delta: float | None = None
    cvd: float | None = None
    if trades:
        deltas = [(-t.size if t.is_buyer_maker else t.size) for t in trades]
        volume_delta = round(sum(deltas), 6)
        cvd = volume_delta
    else:
        unavailable.append("volume_delta_and_cvd (tick trade feed not provided)")

    if open_interest is None:
        unavailable.append("open_interest (derivatives feed not provided)")
    ob_imbalance: float | None = None
    if order_book is not None:
        ob_imbalance = order_book.imbalance_ratio
    else:
        unavailable.append("order_book_depth (Level 2 snapshot not provided)")
    if liquidation_24h_usd is None:
        unavailable.append("liquidation_data (liquidation feed not provided)")

    return VolumeOrderFlowAnalysis(
        latest_volume=round(latest_vol, 6),
        average_volume=round(avg_vol, 6),
        relative_volume=round(rel_vol, 4),
        volume_spike=rel_vol >= spike_threshold and avg_vol > 0,
        poc_price=poc,
        value_area_low=val,
        value_area_high=vah,
        vwap_price=round(latest_vwap, 6) if latest_vwap is not None else None,
        price_vs_vwap=price_vs_vwap,
        volume_delta=volume_delta,
        cumulative_volume_delta=cvd,
        open_interest=open_interest,
        order_book_imbalance=ob_imbalance,
        liquidation_24h_usd=liquidation_24h_usd,
        unavailable_metrics=unavailable,
    )
