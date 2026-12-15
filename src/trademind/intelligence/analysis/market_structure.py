"""Phase 18.1 causal advanced market-structure analysis (swings, trend, BOS, CHoCH, ranges)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from trademind.core.exceptions import AnalysisError
from trademind.core.models import OHLCVBar, SignalDirection, Timeframe
from trademind.intelligence.analysis.engine import prepare_closed_bars
from trademind.intelligence.analysis.price_action import detect_swings
from trademind.intelligence.indicators.engine import IndicatorEngine


class TrendClassification(StrEnum):
    STRONG_BULLISH = "strong_bullish_trend"
    BULLISH = "bullish_trend"
    WEAK_BULLISH = "weak_bullish_trend"
    SIDEWAYS_RANGING = "sideways_ranging"
    WEAK_BEARISH = "weak_bearish_trend"
    BEARISH = "bearish_trend"
    STRONG_BEARISH = "strong_bearish_trend"
    UNCERTAIN = "uncertain"


class DetailedSwingPoint(BaseModel):
    """Confirmed or unconfirmed swing point with structural classification."""

    index: int
    timestamp: datetime
    price: float
    kind: Literal["high", "low"]
    structure_label: Literal["HH", "HL", "LH", "LL", "EQH", "EQL", "INITIAL"]
    confirmed: bool


class BOSEvent(BaseModel):
    """Causal Break of Structure confirmed by candle close."""

    direction: SignalDirection
    broken_level: float
    broken_swing_timestamp: datetime
    break_timestamp: datetime
    timeframe: Timeframe
    confirmed_by_close: bool = True
    break_strength: float = Field(ge=0.0)


class CHoCHEvent(BaseModel):
    """Change of Character structural shift event (not a guaranteed reversal)."""

    previous_structure: str
    new_structure: str
    broken_level: float
    direction: SignalDirection
    break_timestamp: datetime
    confirmed: bool = True
    confidence: float = Field(ge=0.0, le=1.0)
    disclaimer: str = "CHoCH indicates a structural shift, not a guaranteed trend reversal."


class RangeZone(BaseModel):
    """Consolidation / range boundary analysis with breakout and failed-breakout tracking."""

    in_range: bool
    range_high: float
    range_low: float
    midpoint: float
    range_width: float
    range_width_pct: float
    breakout_attempts: int = 0
    failed_breakouts: int = 0


class AdvancedMarketStructureReport(BaseModel):
    """Complete Phase 18.1 structured market-structure output."""

    symbol: str
    timeframe: Timeframe
    analyzed_at: datetime
    bars_analyzed: int
    current_structure: str
    current_trend: TrendClassification
    swing_points: list[DetailedSwingPoint] = Field(default_factory=list)
    bos_events: list[BOSEvent] = Field(default_factory=list)
    choch_events: list[CHoCHEvent] = Field(default_factory=list)
    range_zone: RangeZone | None = None
    supporting_evidence: list[str] = Field(default_factory=list)
    data_quality_warnings: list[str] = Field(default_factory=list)


class AdvancedMarketStructureAnalyzer:
    """Causal, no-lookahead market-structure engine reusing existing swing & indicator modules."""

    def __init__(self, indicator_engine: IndicatorEngine | None = None) -> None:
        self._indicators = indicator_engine or IndicatorEngine()

    def analyze(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        *,
        sensitivity: int = 2,
        as_of: datetime | None = None,
    ) -> AdvancedMarketStructureReport:
        """Analyze swings, 7-tier trend, causal BOS/CHoCH, and consolidation ranges."""
        if sensitivity < 1 or sensitivity > 10:
            raise AnalysisError(
                "Swing sensitivity must be between 1 and 10.",
                context={"sensitivity": sensitivity},
            )
        ref_time = as_of.astimezone(UTC) if as_of else datetime.now(tz=UTC)
        closed_bars, quality_status, quality_notes = prepare_closed_bars(
            bars, timeframe, as_of=ref_time
        )
        warnings = list(quality_notes)
        if quality_status.value != "valid":
            warnings.append(f"Data quality status: {quality_status.value}.")

        # 1. Confirmed swings (strictly causal: requires `sensitivity` closed bars on the right)
        confirmed_raw = detect_swings(closed_bars, left_right=sensitivity)
        detailed_swings: list[DetailedSwingPoint] = []
        last_high: float | None = None
        last_low: float | None = None

        for sp in confirmed_raw:
            if sp.kind == "high":
                if last_high is None:
                    lbl: Literal["HH", "HL", "LH", "LL", "EQH", "EQL", "INITIAL"] = "INITIAL"
                elif abs(sp.price - last_high) / max(last_high, 1e-9) <= 0.001:
                    lbl = "EQH"
                elif sp.price > last_high:
                    lbl = "HH"
                else:
                    lbl = "LH"
                last_high = sp.price
            else:
                if last_low is None:
                    lbl = "INITIAL"
                elif abs(sp.price - last_low) / max(last_low, 1e-9) <= 0.001:
                    lbl = "EQL"
                elif sp.price > last_low:
                    lbl = "HL"
                else:
                    lbl = "LL"
                last_low = sp.price
            kind_val: Literal["high", "low"] = "high" if sp.kind == "high" else "low"
            detailed_swings.append(
                DetailedSwingPoint(
                    index=sp.index,
                    timestamp=sp.timestamp,
                    price=sp.price,
                    kind=kind_val,
                    structure_label=lbl,
                    confirmed=True,
                )
            )

        # Unconfirmed trailing candidates (within last `sensitivity` bars)
        if len(closed_bars) > sensitivity:
            tail_start = len(closed_bars) - sensitivity
            tail = closed_bars[tail_start:]
            max_bar = max(tail, key=lambda b: b.high)
            min_bar = min(tail, key=lambda b: b.low)
            if last_high is not None and max_bar.high != last_high:
                detailed_swings.append(
                    DetailedSwingPoint(
                        index=closed_bars.index(max_bar),
                        timestamp=max_bar.timestamp,
                        price=max_bar.high,
                        kind="high",
                        structure_label="HH" if max_bar.high > last_high else "LH",
                        confirmed=False,
                    )
                )
            if last_low is not None and min_bar.low != last_low:
                detailed_swings.append(
                    DetailedSwingPoint(
                        index=closed_bars.index(min_bar),
                        timestamp=min_bar.timestamp,
                        price=min_bar.low,
                        kind="low",
                        structure_label="HL" if min_bar.low > last_low else "LL",
                        confirmed=False,
                    )
                )

        # 2. Indicator context for multi-factor trend & ATR break strength
        ind = self._indicators.compute(closed_bars)
        vals = ind.values
        atr_val = vals.get("atr_14")
        adx_val = vals.get("adx_14")
        ema_20 = vals.get("ema_20") or vals.get("ema_12")
        ema_50 = vals.get("ema_50") or vals.get("ema_26")

        # 3. Causal BOS and CHoCH detection (zero future lookahead)
        confirmed_only = [s for s in detailed_swings if s.confirmed]
        bos_events: list[BOSEvent] = []
        choch_events: list[CHoCHEvent] = []

        broken_swing_indices: set[int] = set()
        for i in range(len(closed_bars)):
            bar = closed_bars[i]
            # Only consider swings confirmed by bar `i` (sp.index <= i - sensitivity)
            avail_highs = [
                s for s in confirmed_only if s.kind == "high" and s.index <= i - sensitivity
            ]
            avail_lows = [
                s for s in confirmed_only if s.kind == "low" and s.index <= i - sensitivity
            ]

            if avail_highs:
                ref_h = avail_highs[-1]
                if ref_h.index not in broken_swing_indices and bar.close > ref_h.price:
                    broken_swing_indices.add(ref_h.index)
                    dist = bar.close - ref_h.price
                    strength = (
                        round(dist / atr_val, 3)
                        if atr_val and atr_val > 0
                        else round(dist / ref_h.price * 100.0, 3)
                    )
                    prior_bear = any(
                        s.structure_label in ("LH", "LL")
                        for s in confirmed_only
                        if s.index <= ref_h.index and s.index >= ref_h.index - 20
                    )
                    if prior_bear and ref_h.structure_label == "LH":
                        choch_events.append(
                            CHoCHEvent(
                                previous_structure="bearish_LH_LL",
                                new_structure="bullish_shift",
                                broken_level=ref_h.price,
                                direction=SignalDirection.LONG,
                                break_timestamp=bar.timestamp,
                                confirmed=True,
                                confidence=round(min(0.9, 0.55 + 0.1 * min(strength, 3.0)), 3),
                            )
                        )
                    else:
                        bos_events.append(
                            BOSEvent(
                                direction=SignalDirection.LONG,
                                broken_level=ref_h.price,
                                broken_swing_timestamp=ref_h.timestamp,
                                break_timestamp=bar.timestamp,
                                timeframe=timeframe,
                                confirmed_by_close=True,
                                break_strength=max(0.0, strength),
                            )
                        )

            if avail_lows:
                ref_l = avail_lows[-1]
                if ref_l.index not in broken_swing_indices and bar.close < ref_l.price:
                    broken_swing_indices.add(ref_l.index)
                    dist = ref_l.price - bar.close
                    strength = (
                        round(dist / atr_val, 3)
                        if atr_val and atr_val > 0
                        else round(dist / ref_l.price * 100.0, 3)
                    )
                    prior_bull = any(
                        s.structure_label in ("HH", "HL")
                        for s in confirmed_only
                        if s.index <= ref_l.index and s.index >= ref_l.index - 20
                    )
                    if prior_bull and ref_l.structure_label == "HL":
                        choch_events.append(
                            CHoCHEvent(
                                previous_structure="bullish_HH_HL",
                                new_structure="bearish_shift",
                                broken_level=ref_l.price,
                                direction=SignalDirection.SHORT,
                                break_timestamp=bar.timestamp,
                                confirmed=True,
                                confidence=round(min(0.9, 0.55 + 0.1 * min(strength, 3.0)), 3),
                            )
                        )
                    else:
                        bos_events.append(
                            BOSEvent(
                                direction=SignalDirection.SHORT,
                                broken_level=ref_l.price,
                                broken_swing_timestamp=ref_l.timestamp,
                                break_timestamp=bar.timestamp,
                                timeframe=timeframe,
                                confirmed_by_close=True,
                                break_strength=max(0.0, strength),
                            )
                        )

        # 4. Trend Classification (structure + EMA + ADX combined)
        recent_labels = [s.structure_label for s in confirmed_only[-6:]]
        bull_count = sum(1 for lb in recent_labels if lb in ("HH", "HL"))
        bear_count = sum(1 for lb in recent_labels if lb in ("LH", "LL"))
        ema_bull = ema_20 is not None and ema_50 is not None and ema_20 > ema_50
        ema_bear = ema_20 is not None and ema_50 is not None and ema_20 < ema_50

        if len(confirmed_only) < 3:
            trend = TrendClassification.UNCERTAIN
            cur_struct = "insufficient_swings"
        elif (
            bull_count >= 3
            and bear_count == 0
            and ema_bull
            and (adx_val is None or adx_val >= 25.0)
        ):
            trend = TrendClassification.STRONG_BULLISH
            cur_struct = "HH_HL_bullish"
        elif bull_count >= 2 and bull_count > bear_count:
            trend = TrendClassification.BULLISH if ema_bull else TrendClassification.WEAK_BULLISH
            cur_struct = "HH_HL_bullish"
        elif (
            bear_count >= 3
            and bull_count == 0
            and ema_bear
            and (adx_val is None or adx_val >= 25.0)
        ):
            trend = TrendClassification.STRONG_BEARISH
            cur_struct = "LH_LL_bearish"
        elif bear_count >= 2 and bear_count > bull_count:
            trend = TrendClassification.BEARISH if ema_bear else TrendClassification.WEAK_BEARISH
            cur_struct = "LH_LL_bearish"
        elif bull_count > 0 and bear_count > 0 and (adx_val is None or adx_val < 22.0):
            trend = TrendClassification.SIDEWAYS_RANGING
            cur_struct = "mixed_consolidation"
        elif bull_count == 1 and bear_count == 0:
            trend = TrendClassification.WEAK_BULLISH
            cur_struct = "early_bullish"
        elif bear_count == 1 and bull_count == 0:
            trend = TrendClassification.WEAK_BEARISH
            cur_struct = "early_bearish"
        else:
            trend = TrendClassification.SIDEWAYS_RANGING
            cur_struct = "ranging"

        # 5. Range Identification (consolidation zone, midpoint, breakout / false breakout attempts)
        lookback = closed_bars[-min(25, len(closed_bars)) :]
        r_high = max(b.high for b in lookback)
        r_low = min(b.low for b in lookback)
        # Use confirmed swings inside lookback when available so wicks count as attempts
        conf_highs = [s.price for s in confirmed_only if s.kind == "high"][-3:]
        conf_lows = [s.price for s in confirmed_only if s.kind == "low"][-3:]
        if conf_highs and conf_lows:
            core_high = max(conf_highs)
            core_low = min(conf_lows)
            if core_high > core_low:
                r_high, r_low = core_high, core_low

        width = round(max(0.0, r_high - r_low), 6)
        mid = round((r_high + r_low) / 2.0, 6)
        width_pct = round((width / mid) * 100.0, 3) if mid > 0 else 0.0

        attempts = 0
        failed = 0
        for b in lookback:
            if b.high > r_high:
                attempts += 1
                if b.close <= r_high:
                    failed += 1
            if b.low < r_low:
                attempts += 1
                if b.close >= r_low:
                    failed += 1

        range_zone = RangeZone(
            in_range=trend in (TrendClassification.SIDEWAYS_RANGING, TrendClassification.UNCERTAIN),
            range_high=round(r_high, 6),
            range_low=round(r_low, 6),
            midpoint=mid,
            range_width=width,
            range_width_pct=width_pct,
            breakout_attempts=attempts,
            failed_breakouts=failed,
        )

        evidence = [
            f"Confirmed swings: {len(confirmed_only)} "
            f"(bull_labels={bull_count}, bear_labels={bear_count}).",
            f"BOS events: {len(bos_events)}; CHoCH events: {len(choch_events)}.",
        ]
        if ema_20 is not None and ema_50 is not None:
            evidence.append(f"EMA(20)={ema_20:.4f} vs EMA(50)={ema_50:.4f}.")
        if adx_val is not None:
            evidence.append(f"ADX(14)={adx_val:.2f}.")

        return AdvancedMarketStructureReport(
            symbol=symbol,
            timeframe=timeframe,
            analyzed_at=ref_time,
            bars_analyzed=len(closed_bars),
            current_structure=cur_struct,
            current_trend=trend,
            swing_points=detailed_swings,
            bos_events=bos_events,
            choch_events=choch_events,
            range_zone=range_zone,
            supporting_evidence=evidence,
            data_quality_warnings=warnings,
        )
