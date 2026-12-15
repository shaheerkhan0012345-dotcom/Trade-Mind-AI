"""Phase 18.4 multi-timeframe alignment, conflict detection, and confluence scoring engine."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, OHLCVBar, SignalDirection, Timeframe
from trademind.intelligence.analysis.advanced_price_action import AdvancedPriceActionAnalyzer
from trademind.intelligence.analysis.engine import TIMEFRAME_DURATIONS, prepare_closed_bars
from trademind.intelligence.analysis.liquidity_sr import LiquiditySRAnalyzer
from trademind.intelligence.analysis.market_structure import (
    AdvancedMarketStructureAnalyzer,
    TrendClassification,
)
from trademind.intelligence.indicators.engine import IndicatorEngine
from trademind.intelligence.market_data.markets import MARKET_PROFILES


class TimeframeRole(StrEnum):
    HIGHER = "higher"
    MIDDLE = "middle"
    LOWER = "lower"


class ConfluenceWeights(BaseModel):
    """Configurable non-overlapping weights for confluence scoring (sum <= 1.0)."""

    htf_trend_alignment: float = Field(default=0.25, ge=0.0, le=1.0)
    structure_alignment: float = Field(default=0.20, ge=0.0, le=1.0)
    liquidity_event: float = Field(default=0.10, ge=0.0, le=1.0)
    sr_proximity: float = Field(default=0.15, ge=0.0, le=1.0)
    price_action_confirmation: float = Field(default=0.10, ge=0.0, le=1.0)
    momentum_confirmation: float = Field(default=0.10, ge=0.0, le=1.0)
    volume_confirmation: float = Field(default=0.05, ge=0.0, le=1.0)
    rr_feasibility: float = Field(default=0.05, ge=0.0, le=1.0)


class TimeframeAnalysisSummary(BaseModel):
    """Structured analysis summary for one timeframe role."""

    timeframe: Timeframe
    role: TimeframeRole
    bars_analyzed: int
    last_closed_timestamp: datetime
    stale: bool = False
    missing_candle_gaps: int = 0
    trend: TrendClassification
    direction_bias: SignalDirection
    structure: str
    momentum_bias: SignalDirection
    bos_count: int = 0
    choch_count: int = 0
    sweep_count: int = 0
    volume_confirmed: bool = False
    warnings: list[str] = Field(default_factory=list)


class MultiTimeframeConfluenceReport(BaseModel):
    """Complete Phase 18.4 multi-timeframe and confluence output."""

    symbol: str
    asset_class: AssetClass
    analyzed_at: datetime
    timeframe_analyses: list[TimeframeAnalysisSummary] = Field(default_factory=list)
    overall_direction: SignalDirection
    agreements: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    confluence_score: float = Field(ge=0.0, le=1.0)
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    score_disclaimer: str = (
        "Heuristic confluence ranking score only; NOT a statistical probability of profit."
    )
    missing_data: list[str] = Field(default_factory=list)
    conclusion: str


def _trend_to_dir(trend: TrendClassification) -> SignalDirection:
    if trend in (
        TrendClassification.STRONG_BULLISH,
        TrendClassification.BULLISH,
        TrendClassification.WEAK_BULLISH,
    ):
        return SignalDirection.LONG
    if trend in (
        TrendClassification.STRONG_BEARISH,
        TrendClassification.BEARISH,
        TrendClassification.WEAK_BEARISH,
    ):
        return SignalDirection.SHORT
    return SignalDirection.NEUTRAL


class MultiTimeframeConfluenceEngine:
    """Combines causal HTF/MTF/LTF evidence without lookahead or double-counting."""

    def __init__(
        self,
        *,
        weights: ConfluenceWeights | None = None,
        indicator_engine: IndicatorEngine | None = None,
        structure_analyzer: AdvancedMarketStructureAnalyzer | None = None,
        liquidity_analyzer: LiquiditySRAnalyzer | None = None,
        price_action_analyzer: AdvancedPriceActionAnalyzer | None = None,
    ) -> None:
        self.weights = weights or ConfluenceWeights()
        self._indicators = indicator_engine or IndicatorEngine()
        self._structure = structure_analyzer or AdvancedMarketStructureAnalyzer(self._indicators)
        self._liquidity = liquidity_analyzer or LiquiditySRAnalyzer()
        self._pa = price_action_analyzer or AdvancedPriceActionAnalyzer(
            indicator_engine=self._indicators,
            structure_analyzer=self._structure,
            liquidity_analyzer=self._liquidity,
        )

    def analyze(
        self,
        symbol: str,
        *,
        asset_class: AssetClass = AssetClass.CRYPTO,
        bars_by_role: dict[TimeframeRole, tuple[Timeframe, list[OHLCVBar]]],
        rr_feasible: bool = True,
        stale_multiplier: float = 4.0,
        as_of: datetime | None = None,
    ) -> MultiTimeframeConfluenceReport:
        """Analyze configured HTF/MTF/LTF candles and compute non-inflated confluence."""
        ref_time = as_of.astimezone(UTC) if as_of else datetime.now(tz=UTC)
        profile = MARKET_PROFILES[asset_class]
        summaries: list[TimeframeAnalysisSummary] = []
        missing_data: list[str] = []

        near_sr_any = False
        sweep_aligned_any = False
        pa_confirmed_any = False
        vol_confirmed_any = False
        mom_dirs: dict[TimeframeRole, SignalDirection] = {}

        for role in (TimeframeRole.HIGHER, TimeframeRole.MIDDLE, TimeframeRole.LOWER):
            if role not in bars_by_role:
                missing_data.append(f"Missing {role.value} timeframe data.")
                continue
            tf, raw_bars = bars_by_role[role]
            if tf not in profile.supported_timeframes:
                missing_data.append(
                    f"Timeframe {tf.value} ({role.value}) is not listed as supported for "
                    f"{asset_class.value}."
                )
                continue
            if not raw_bars:
                missing_data.append(f"Empty bars for {role.value} timeframe ({tf.value}).")
                continue

            closed, qual_status, qual_notes = prepare_closed_bars(raw_bars, tf, as_of=ref_time)
            dur = TIMEFRAME_DURATIONS[tf]
            latest_ts = closed[-1].timestamp
            stale = (ref_time - latest_ts) > dur * stale_multiplier

            gap_count = 0
            for i in range(1, len(closed)):
                if (closed[i].timestamp - closed[i - 1].timestamp) > dur * 1.5:
                    gap_count += 1

            warns = list(qual_notes)
            if qual_status.value != "valid":
                warns.append(f"Quality status: {qual_status.value}.")
            if stale:
                warns.append(f"{role.value} ({tf.value}) data is stale at {ref_time.isoformat()}.")
            if gap_count > 0:
                warns.append(f"Detected {gap_count} missing-candle gap(s) in {tf.value}.")

            st_rep = self._structure.analyze(symbol, tf, closed, as_of=ref_time)
            liq_rep = self._liquidity.analyze(
                symbol, tf, closed, asset_class=asset_class, as_of=ref_time
            )
            pa_rep = self._pa.analyze(symbol, tf, closed, asset_class=asset_class, as_of=ref_time)
            ind_vals = self._indicators.compute(closed).values

            rsi = ind_vals.get("rsi_14")
            macd_h = ind_vals.get("macd_hist")
            mom_score = 0
            if rsi is not None:
                mom_score += 1 if rsi >= 55 else (-1 if rsi <= 45 else 0)
            if macd_h is not None:
                mom_score += 1 if macd_h > 0 else (-1 if macd_h < 0 else 0)
            mom_dir = (
                SignalDirection.LONG
                if mom_score > 0
                else (SignalDirection.SHORT if mom_score < 0 else SignalDirection.NEUTRAL)
            )
            mom_dirs[role] = mom_dir

            if any(
                abs(z.distance_pct) <= 0.8 for z in liq_rep.support_zones + liq_rep.resistance_zones
            ):
                near_sr_any = True
            if any(sw.reversal_confirmed for sw in liq_rep.sweep_events):
                sweep_aligned_any = True
            if any(p.confirmed for p in pa_rep.patterns[-5:]):
                pa_confirmed_any = True
            if liq_rep.volume_report.volume_confirmation:
                vol_confirmed_any = True

            summaries.append(
                TimeframeAnalysisSummary(
                    timeframe=tf,
                    role=role,
                    bars_analyzed=len(closed),
                    last_closed_timestamp=latest_ts,
                    stale=stale,
                    missing_candle_gaps=gap_count,
                    trend=st_rep.current_trend,
                    direction_bias=_trend_to_dir(st_rep.current_trend),
                    structure=st_rep.current_structure,
                    momentum_bias=mom_dir,
                    bos_count=len(st_rep.bos_events),
                    choch_count=len(st_rep.choch_events),
                    sweep_count=len(liq_rep.sweep_events),
                    volume_confirmed=liq_rep.volume_report.volume_confirmation,
                    warnings=warns,
                )
            )

        # Cross-timeframe agreement & conflict detection
        by_role = {s.role: s for s in summaries}
        htf = by_role.get(TimeframeRole.HIGHER)
        mtf = by_role.get(TimeframeRole.MIDDLE)
        ltf = by_role.get(TimeframeRole.LOWER)

        agreements: list[str] = []
        conflicts: list[str] = []

        if htf is None:
            conflicts.append("Higher-timeframe data missing; cannot establish broader trend.")
        if htf and htf.stale:
            conflicts.append(f"Higher timeframe ({htf.timeframe.value}) is stale.")

        non_neutral = [s for s in summaries if s.direction_bias != SignalDirection.NEUTRAL]
        if (
            htf
            and ltf
            and htf.direction_bias != SignalDirection.NEUTRAL
            and ltf.direction_bias != SignalDirection.NEUTRAL
        ):
            if htf.direction_bias == ltf.direction_bias:
                agreements.append(
                    f"HTF ({htf.timeframe.value}) and LTF ({ltf.timeframe.value}) "
                    f"align {htf.direction_bias.value}."
                )
            else:
                conflicts.append(
                    f"Directional conflict: HTF ({htf.timeframe.value}) is "
                    f"{htf.direction_bias.value} while LTF ({ltf.timeframe.value}) "
                    f"is {ltf.direction_bias.value}."
                )

        if (
            htf
            and mtf
            and htf.direction_bias != SignalDirection.NEUTRAL
            and mtf.direction_bias != SignalDirection.NEUTRAL
        ):
            if htf.direction_bias == mtf.direction_bias:
                agreements.append(
                    f"HTF ({htf.timeframe.value}) and MTF ({mtf.timeframe.value}) "
                    f"agree {htf.direction_bias.value}."
                )
            else:
                conflicts.append(
                    f"Structure conflict between HTF ({htf.direction_bias.value}) "
                    f"and MTF ({mtf.direction_bias.value})."
                )

        if len(set(mom_dirs.values()) - {SignalDirection.NEUTRAL}) > 1:
            conflicts.append("Contradictory momentum across timeframes.")

        # Determine overall direction (conflict forces NEUTRAL / NO_TRADE)
        if conflicts or not non_neutral or htf is None:
            overall_dir = SignalDirection.NEUTRAL
        else:
            overall_dir = (
                htf.direction_bias
                if htf.direction_bias != SignalDirection.NEUTRAL
                else non_neutral[0].direction_bias
            )

        # Deduplicated confluence score (missing evidence contributes 0.0)
        w = self.weights
        htf_ok = (
            htf is not None
            and not htf.stale
            and htf.direction_bias != SignalDirection.NEUTRAL
            and not conflicts
        )
        struct_ok = (
            mtf is not None
            and mtf.direction_bias == overall_dir
            and overall_dir != SignalDirection.NEUTRAL
        )
        mom_ok = (
            overall_dir != SignalDirection.NEUTRAL
            and any(d == overall_dir for d in mom_dirs.values())
            and "Contradictory momentum across timeframes." not in conflicts
        )

        breakdown = {
            "htf_trend_alignment": w.htf_trend_alignment if htf_ok else 0.0,
            "structure_alignment": w.structure_alignment if struct_ok else 0.0,
            "liquidity_event": w.liquidity_event if sweep_aligned_any else 0.0,
            "sr_proximity": w.sr_proximity if near_sr_any else 0.0,
            "price_action_confirmation": w.price_action_confirmation if pa_confirmed_any else 0.0,
            "momentum_confirmation": w.momentum_confirmation if mom_ok else 0.0,
            "volume_confirmation": w.volume_confirmation if vol_confirmed_any else 0.0,
            "rr_feasibility": w.rr_feasibility if (rr_feasible and not conflicts) else 0.0,
        }
        total_score = round(min(1.0, sum(breakdown.values())), 3)

        if overall_dir == SignalDirection.NEUTRAL:
            conclusion = (
                "NO_TRADE: conflicting or insufficient multi-timeframe evidence "
                f"({len(conflicts)} conflict(s), {len(missing_data)} missing item(s))."
            )
        else:
            conclusion = (
                f"Directional alignment={overall_dir.value} with confluence={total_score:.2f} "
                "(ranking heuristic only, not a profit probability)."
            )

        return MultiTimeframeConfluenceReport(
            symbol=symbol,
            asset_class=asset_class,
            analyzed_at=ref_time,
            timeframe_analyses=summaries,
            overall_direction=overall_dir,
            agreements=agreements,
            conflicts=conflicts,
            confluence_score=total_score,
            score_breakdown=breakdown,
            missing_data=missing_data,
            conclusion=conclusion,
        )
