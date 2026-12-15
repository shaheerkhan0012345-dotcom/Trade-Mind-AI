"""Phase 18.3 contextual candlestick, price-action event, FVG, and order-block engine."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, OHLCVBar, SignalDirection, Timeframe
from trademind.intelligence.analysis.engine import prepare_closed_bars
from trademind.intelligence.analysis.liquidity_sr import LiquiditySRAnalyzer
from trademind.intelligence.analysis.market_structure import (
    AdvancedMarketStructureAnalyzer,
    TrendClassification,
)
from trademind.intelligence.indicators.engine import IndicatorEngine


class PriceActionConfig(BaseModel):
    """Configurable thresholds for candlestick and price-action detection."""

    doji_body_ratio: float = Field(default=0.10, gt=0.0, lt=0.5)
    pin_wick_to_body_min: float = Field(default=2.0, ge=1.2)
    momentum_body_to_range_min: float = Field(default=0.70, gt=0.4, le=1.0)
    momentum_atr_min: float = Field(default=1.2, gt=0.0)
    displacement_atr_min: float = Field(default=1.5, gt=0.0)
    fvg_min_gap_pct: float = Field(default=0.0005, ge=0.0)
    compression_lookback: int = Field(default=5, ge=3, le=20)
    compression_atr_ratio_max: float = Field(default=0.65, gt=0.0, le=1.0)


class CandlestickPatternFinding(BaseModel):
    """Contextualized candlestick pattern with heuristic evidence score (not win probability)."""

    pattern: Literal[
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
    ]
    direction: SignalDirection
    timestamp: datetime
    timeframe: Timeframe
    price_level: float
    body_to_wick_ratio: float
    relative_size_atr: float | None = None
    volume_confirmed: bool = False
    near_sr_or_liquidity: bool = False
    context_aligned: bool = False
    confirmed: bool = False
    evidence_score: float = Field(ge=0.0, le=1.0)
    score_disclaimer: str = (
        "Heuristic evidence alignment score only; NOT a calibrated statistical probability."
    )


class PriceActionEvent(BaseModel):
    """Objective price-action event with timestamps and context."""

    event_type: Literal[
        "bullish_displacement",
        "bearish_displacement",
        "rejection_candle",
        "failed_breakout",
        "breakout_retest",
        "pullback",
        "momentum_continuation",
        "compression",
    ]
    direction: SignalDirection
    timestamp: datetime
    timeframe: Timeframe
    price_level: float
    evidence: str
    evidence_score: float = Field(ge=0.0, le=1.0)


class DetailedFVG(BaseModel):
    """Three-candle Fair Value Gap with mitigation and invalidation tracking."""

    direction: SignalDirection
    lower: float
    upper: float
    gap_pct: float
    formation_timestamp: datetime
    mitigation_pct: float = Field(ge=0.0, le=1.0)
    fully_mitigated: bool
    invalidated: bool


class AlgorithmicOrderBlock(BaseModel):
    """Reproducible algorithmic order-block zone (not verified institutional orders)."""

    direction: SignalDirection
    zone_low: float
    zone_high: float
    formation_timestamp: datetime
    displacement_atr: float | None = None
    associated_structure_break: bool
    mitigated: bool
    invalidated: bool
    invalidation_condition: str
    label: str = "Algorithmically identified zone, not verified institutional orders."


class AdvancedPriceActionReport(BaseModel):
    """Complete Phase 18.3 structured price-action report."""

    symbol: str
    timeframe: Timeframe
    analyzed_at: datetime
    bars_analyzed: int
    patterns: list[CandlestickPatternFinding] = Field(default_factory=list)
    events: list[PriceActionEvent] = Field(default_factory=list)
    fvgs: list[DetailedFVG] = Field(default_factory=list)
    order_blocks: list[AlgorithmicOrderBlock] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AdvancedPriceActionAnalyzer:
    """Contextual price-action engine reusing closed-bar, structure, S/R, and indicator modules."""

    def __init__(
        self,
        *,
        config: PriceActionConfig | None = None,
        indicator_engine: IndicatorEngine | None = None,
        structure_analyzer: AdvancedMarketStructureAnalyzer | None = None,
        liquidity_analyzer: LiquiditySRAnalyzer | None = None,
    ) -> None:
        self.config = config or PriceActionConfig()
        self._indicators = indicator_engine or IndicatorEngine()
        self._structure = structure_analyzer or AdvancedMarketStructureAnalyzer(self._indicators)
        self._liquidity = liquidity_analyzer or LiquiditySRAnalyzer()

    def analyze(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        *,
        asset_class: AssetClass = AssetClass.CRYPTO,
        as_of: datetime | None = None,
    ) -> AdvancedPriceActionReport:
        ref_time = as_of.astimezone(UTC) if as_of else datetime.now(tz=UTC)
        closed_bars, quality_status, quality_notes = prepare_closed_bars(
            bars, timeframe, as_of=ref_time
        )
        warnings = list(quality_notes)
        if quality_status.value != "valid":
            warnings.append(f"Data quality: {quality_status.value}.")

        ind = self._indicators.compute(closed_bars)
        atr_val = ind.values.get("atr_14")
        struct_rep = self._structure.analyze(symbol, timeframe, closed_bars, as_of=ref_time)
        liq_rep = self._liquidity.analyze(
            symbol, timeframe, closed_bars, asset_class=asset_class, as_of=ref_time
        )
        vol_ok = liq_rep.volume_report.volume_confirmation

        ref_levels = [lvl.price for lvl in liq_rep.liquidity_levels] + [
            z.midpoint for z in liq_rep.support_zones + liq_rep.resistance_zones
        ]

        def _near_level(px: float) -> bool:
            return any(abs(px - lv) / max(lv, 1e-9) <= 0.006 for lv in ref_levels)

        bull_trend = struct_rep.current_trend in (
            TrendClassification.STRONG_BULLISH,
            TrendClassification.BULLISH,
            TrendClassification.WEAK_BULLISH,
        )
        bear_trend = struct_rep.current_trend in (
            TrendClassification.STRONG_BEARISH,
            TrendClassification.BEARISH,
            TrendClassification.WEAK_BEARISH,
        )

        def _score_pattern(
            direction: SignalDirection,
            rel_atr: float | None,
            near_sr: bool,
            aligned: bool,
        ) -> float:
            s = 0.35
            if aligned:
                s += 0.2
            if near_sr:
                s += 0.2
            if vol_ok:
                s += 0.15
            if rel_atr is not None and rel_atr >= 1.0:
                s += 0.1
            return round(min(1.0, s), 3)

        patterns: list[CandlestickPatternFinding] = []
        events: list[PriceActionEvent] = []
        cfg = self.config
        tf_bonus = 0.0

        for i in range(len(closed_bars)):
            cur = closed_bars[i]
            rng = cur.high - cur.low
            if rng <= 0:
                continue
            body = abs(cur.close - cur.open)
            upper_w = cur.high - max(cur.open, cur.close)
            lower_w = min(cur.open, cur.close) - cur.low
            wick_sum = upper_w + lower_w
            b_to_w = round(body / max(wick_sum, 1e-9), 3)
            rel_atr = round(rng / atr_val, 3) if atr_val and atr_val > 0 else None
            near_sr = _near_level(cur.close)
            bull_c = cur.close > cur.open
            bear_c = cur.close < cur.open

            def _add_pat(
                name: Any,
                direction: SignalDirection,
                *,
                confirmed: bool = False,
                bar: OHLCVBar = cur,
                bw: float = b_to_w,
                ra: float | None = rel_atr,
                nsr: bool = near_sr,
            ) -> None:
                aligned = (
                    (direction == SignalDirection.LONG and (bull_trend or nsr))
                    or (direction == SignalDirection.SHORT and (bear_trend or nsr))
                    or direction == SignalDirection.NEUTRAL
                )
                patterns.append(
                    CandlestickPatternFinding(
                        pattern=name,
                        direction=direction,
                        timestamp=bar.timestamp,
                        timeframe=timeframe,
                        price_level=bar.close,
                        body_to_wick_ratio=bw,
                        relative_size_atr=ra,
                        volume_confirmed=vol_ok,
                        near_sr_or_liquidity=nsr,
                        context_aligned=aligned,
                        confirmed=confirmed,
                        evidence_score=min(
                            1.0, _score_pattern(direction, ra, nsr, aligned) + tf_bonus
                        ),
                    )
                )

            # Single-candle patterns
            if body / rng <= cfg.doji_body_ratio:
                _add_pat("doji", SignalDirection.NEUTRAL)

            if lower_w >= cfg.pin_wick_to_body_min * max(body, 1e-9) and upper_w <= 0.30 * rng:
                _add_pat("hammer", SignalDirection.LONG, confirmed=bull_c)
                _add_pat("pin_bar", SignalDirection.LONG, confirmed=bull_c)
                events.append(
                    PriceActionEvent(
                        event_type="rejection_candle",
                        direction=SignalDirection.LONG,
                        timestamp=cur.timestamp,
                        timeframe=timeframe,
                        price_level=cur.low,
                        evidence="Long lower rejection wick.",
                        evidence_score=0.65 if near_sr else 0.45,
                    )
                )

            if upper_w >= cfg.pin_wick_to_body_min * max(body, 1e-9) and lower_w <= 0.30 * rng:
                _add_pat("shooting_star", SignalDirection.SHORT, confirmed=bear_c)
                _add_pat("pin_bar", SignalDirection.SHORT, confirmed=bear_c)
                events.append(
                    PriceActionEvent(
                        event_type="rejection_candle",
                        direction=SignalDirection.SHORT,
                        timestamp=cur.timestamp,
                        timeframe=timeframe,
                        price_level=cur.high,
                        evidence="Long upper rejection wick.",
                        evidence_score=0.65 if near_sr else 0.45,
                    )
                )

            if (body / rng) >= cfg.momentum_body_to_range_min and (
                rel_atr is None or rel_atr >= cfg.momentum_atr_min
            ):
                m_dir = SignalDirection.LONG if bull_c else SignalDirection.SHORT
                _add_pat("strong_momentum_candle", m_dir, confirmed=True)
                if rel_atr is not None and rel_atr >= cfg.displacement_atr_min:
                    events.append(
                        PriceActionEvent(
                            event_type="bullish_displacement" if bull_c else "bearish_displacement",
                            direction=m_dir,
                            timestamp=cur.timestamp,
                            timeframe=timeframe,
                            price_level=cur.close,
                            evidence=f"Displacement candle ({rel_atr:.2f}x ATR).",
                            evidence_score=0.75 if vol_ok else 0.60,
                        )
                    )

            # 2-candle patterns
            if i >= 1:
                prev = closed_bars[i - 1]
                prev_body = abs(prev.close - prev.open)
                if cur.high <= prev.high and cur.low >= prev.low:
                    _add_pat("inside_bar", SignalDirection.NEUTRAL)
                if cur.high > prev.high and cur.low < prev.low:
                    _add_pat(
                        "outside_bar", SignalDirection.LONG if bull_c else SignalDirection.SHORT
                    )
                if (
                    prev.close < prev.open
                    and bull_c
                    and cur.open <= prev.close
                    and cur.close >= prev.open
                    and body > prev_body
                ):
                    _add_pat("bullish_engulfing", SignalDirection.LONG, confirmed=True)
                if (
                    prev.close > prev.open
                    and bear_c
                    and cur.open >= prev.close
                    and cur.close <= prev.open
                    and body > prev_body
                ):
                    _add_pat("bearish_engulfing", SignalDirection.SHORT, confirmed=True)

            # 3-candle patterns (Morning Star / Evening Star)
            if i >= 2:
                c1, c2, c3 = closed_bars[i - 2], closed_bars[i - 1], cur
                c1_rng = max(c1.high - c1.low, 1e-9)
                c2_rng = max(c2.high - c2.low, 1e-9)
                c1_mid = (c1.open + c1.close) / 2.0
                c2_small = abs(c2.close - c2.open) / c2_rng <= 0.35
                if (
                    c1.close < c1.open
                    and abs(c1.close - c1.open) / c1_rng >= 0.5
                    and c2_small
                    and c3.close > c3.open
                    and c3.close >= c1_mid
                ):
                    _add_pat("morning_star", SignalDirection.LONG, confirmed=True)
                if (
                    c1.close > c1.open
                    and abs(c1.close - c1.open) / c1_rng >= 0.5
                    and c2_small
                    and c3.close < c3.open
                    and c3.close <= c1_mid
                ):
                    _add_pat("evening_star", SignalDirection.SHORT, confirmed=True)

        # Compression detection on recent bars
        if atr_val and atr_val > 0 and len(closed_bars) >= cfg.compression_lookback:
            comp_slice = closed_bars[-cfg.compression_lookback :]
            avg_rng = sum(b.high - b.low for b in comp_slice) / len(comp_slice)
            if avg_rng / atr_val <= cfg.compression_atr_ratio_max:
                events.append(
                    PriceActionEvent(
                        event_type="compression",
                        direction=SignalDirection.NEUTRAL,
                        timestamp=closed_bars[-1].timestamp,
                        timeframe=timeframe,
                        price_level=closed_bars[-1].close,
                        evidence=(
                            f"Narrow {cfg.compression_lookback}-bar avg range "
                            f"({avg_rng / atr_val:.2f}x ATR)."
                        ),
                        evidence_score=0.60,
                    )
                )

        # Breakout retest & pullback context
        if struct_rep.bos_events:
            last_bos = struct_rep.bos_events[-1]
            last_bar = closed_bars[-1]
            if (
                last_bar.timestamp > last_bos.break_timestamp
                and abs(last_bar.low - last_bos.broken_level) / max(last_bos.broken_level, 1e-9)
                <= 0.005
                and last_bar.close > last_bos.broken_level
                and last_bos.direction == SignalDirection.LONG
            ):
                events.append(
                    PriceActionEvent(
                        event_type="breakout_retest",
                        direction=SignalDirection.LONG,
                        timestamp=last_bar.timestamp,
                        timeframe=timeframe,
                        price_level=last_bos.broken_level,
                        evidence=(
                            f"Bullish retest holding broken level {last_bos.broken_level:.4f}."
                        ),
                        evidence_score=0.70,
                    )
                )

        # 3-candle FVG detection with mitigation % and invalidation
        fvgs: list[DetailedFVG] = []
        for i in range(2, len(closed_bars)):
            c1, c3 = closed_bars[i - 2], closed_bars[i]
            if c3.low > c1.high:
                gap_pct = (c3.low - c1.high) / max(c1.high, 1e-9)
                if gap_pct < cfg.fvg_min_gap_pct:
                    continue
                gap_h = c3.low - c1.high
                deepest = c3.low
                invalidated = False
                for j in range(i + 1, len(closed_bars)):
                    b = closed_bars[j]
                    deepest = min(deepest, b.low)
                    if b.close < c1.high:
                        invalidated = True
                mit_pct = round(min(1.0, max(0.0, (c3.low - deepest) / gap_h)), 3)
                fvgs.append(
                    DetailedFVG(
                        direction=SignalDirection.LONG,
                        lower=c1.high,
                        upper=c3.low,
                        gap_pct=round(gap_pct, 5),
                        formation_timestamp=c3.timestamp,
                        mitigation_pct=mit_pct,
                        fully_mitigated=mit_pct >= 1.0,
                        invalidated=invalidated,
                    )
                )
            elif c3.high < c1.low:
                gap_pct = (c1.low - c3.high) / max(c1.low, 1e-9)
                if gap_pct < cfg.fvg_min_gap_pct:
                    continue
                gap_h = c1.low - c3.high
                highest = c3.high
                invalidated = False
                for j in range(i + 1, len(closed_bars)):
                    b = closed_bars[j]
                    highest = max(highest, b.high)
                    if b.close > c1.low:
                        invalidated = True
                mit_pct = round(min(1.0, max(0.0, (highest - c3.high) / gap_h)), 3)
                fvgs.append(
                    DetailedFVG(
                        direction=SignalDirection.SHORT,
                        lower=c3.high,
                        upper=c1.low,
                        gap_pct=round(gap_pct, 5),
                        formation_timestamp=c3.timestamp,
                        mitigation_pct=mit_pct,
                        fully_mitigated=mit_pct >= 1.0,
                        invalidated=invalidated,
                    )
                )

        # Algorithmic Order Blocks (last opposite candle before displacement + BOS)
        obs: list[AlgorithmicOrderBlock] = []
        bos_times = {b.break_timestamp for b in struct_rep.bos_events}
        for i in range(1, len(closed_bars)):
            prev_b, cur_b = closed_bars[i - 1], closed_bars[i]
            disp_atr = (
                round((cur_b.high - cur_b.low) / atr_val, 3) if atr_val and atr_val > 0 else None
            )
            if disp_atr is not None and disp_atr < cfg.displacement_atr_min:
                continue
            if (
                prev_b.close < prev_b.open
                and cur_b.close > cur_b.open
                and cur_b.close > prev_b.high
            ):
                mitigated = any(
                    closed_bars[j].low <= prev_b.high for j in range(i + 1, len(closed_bars))
                )
                invalidated = any(
                    closed_bars[j].close < prev_b.low for j in range(i + 1, len(closed_bars))
                )
                obs.append(
                    AlgorithmicOrderBlock(
                        direction=SignalDirection.LONG,
                        zone_low=prev_b.low,
                        zone_high=prev_b.high,
                        formation_timestamp=prev_b.timestamp,
                        displacement_atr=disp_atr,
                        associated_structure_break=cur_b.timestamp in bos_times,
                        mitigated=mitigated,
                        invalidated=invalidated,
                        invalidation_condition=f"Candle close below {prev_b.low:.4f}.",
                    )
                )
            elif (
                prev_b.close > prev_b.open and cur_b.close < cur_b.open and cur_b.close < prev_b.low
            ):
                mitigated = any(
                    closed_bars[j].high >= prev_b.low for j in range(i + 1, len(closed_bars))
                )
                invalidated = any(
                    closed_bars[j].close > prev_b.high for j in range(i + 1, len(closed_bars))
                )
                obs.append(
                    AlgorithmicOrderBlock(
                        direction=SignalDirection.SHORT,
                        zone_low=prev_b.low,
                        zone_high=prev_b.high,
                        formation_timestamp=prev_b.timestamp,
                        displacement_atr=disp_atr,
                        associated_structure_break=cur_b.timestamp in bos_times,
                        mitigated=mitigated,
                        invalidated=invalidated,
                        invalidation_condition=f"Candle close above {prev_b.high:.4f}.",
                    )
                )

        return AdvancedPriceActionReport(
            symbol=symbol,
            timeframe=timeframe,
            analyzed_at=ref_time,
            bars_analyzed=len(closed_bars),
            patterns=patterns,
            events=events,
            fvgs=fvgs,
            order_blocks=obs,
            warnings=warnings,
        )
