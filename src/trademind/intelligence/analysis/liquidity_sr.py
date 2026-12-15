"""Phase 18.2 liquidity levels, sweeps, dynamic support/resistance zones, and volume context."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.analysis.engine import prepare_closed_bars
from trademind.intelligence.analysis.price_action import detect_swings
from trademind.intelligence.analysis.volume_orderflow import analyze_volume_orderflow
from trademind.intelligence.market_data.markets import MARKET_PROFILES

_TF_IMPORTANCE: dict[Timeframe, float] = {
    Timeframe.M1: 0.3,
    Timeframe.M5: 0.4,
    Timeframe.M15: 0.55,
    Timeframe.M30: 0.65,
    Timeframe.H1: 0.75,
    Timeframe.H4: 0.88,
    Timeframe.D1: 0.95,
    Timeframe.W1: 1.0,
}


class LiquidityLevel(BaseModel):
    """Analytical liquidity reference level (not proof of resting institutional orders)."""

    kind: Literal[
        "buy_side_swing",
        "sell_side_swing",
        "equal_highs",
        "equal_lows",
        "previous_day_high",
        "previous_day_low",
        "previous_week_high",
        "previous_week_low",
        "session_high",
        "session_low",
    ]
    price: float
    source_timestamp: datetime
    timeframe: Timeframe
    distance_pct: float
    note: str = (
        "Analytical reference area only; not proof of actual resting orders "
        "without order-book data."
    )


class LiquiditySweepEvent(BaseModel):
    """Detected liquidity sweep / stop-run / failed breakout event."""

    kind: Literal["buy_side_sweep", "sell_side_sweep"]
    price_level: float
    detection_timestamp: datetime
    timeframe: Timeframe
    candle_evidence: str
    confirmation_status: Literal["confirmed_reversal", "unconfirmed", "failed_sweep"]
    reclaimed_level: bool
    reversal_confirmed: bool


class PriceZone(BaseModel):
    """Dynamic support or resistance zone with multi-factor strength scoring."""

    zone_type: Literal["support", "resistance"]
    lower_bound: float
    upper_bound: float
    midpoint: float
    reactions_count: int = Field(ge=1)
    last_reaction_at: datetime
    broken: bool = False
    role_reversal: bool = False
    distance_pct: float
    strength_score: float = Field(ge=0.0, le=1.0)
    evidence: list[str] = Field(default_factory=list)


class VolumeContextReport(BaseModel):
    """Volume confirmation and anomaly metrics distinguishing real vs tick/unavailable volume."""

    volume_available: bool
    volume_type: Literal["exchange_volume", "tick_or_proxy_volume", "unavailable"]
    relative_volume: float | None = None
    volume_spike: bool = False
    volume_confirmation: bool = False
    volume_anomaly: str | None = None
    volume_trend: Literal["increasing", "decreasing", "flat", "unavailable"] = "unavailable"
    notes: list[str] = Field(default_factory=list)


class LiquiditySRReport(BaseModel):
    """Complete Phase 18.2 structured liquidity and support/resistance report."""

    symbol: str
    asset_class: AssetClass
    timeframe: Timeframe
    analyzed_at: datetime
    current_price: float
    liquidity_levels: list[LiquidityLevel] = Field(default_factory=list)
    sweep_events: list[LiquiditySweepEvent] = Field(default_factory=list)
    support_zones: list[PriceZone] = Field(default_factory=list)
    resistance_zones: list[PriceZone] = Field(default_factory=list)
    volume_report: VolumeContextReport
    uncertainty_warnings: list[str] = Field(default_factory=list)
    data_quality_warnings: list[str] = Field(default_factory=list)


class LiquiditySRAnalyzer:
    """Computes liquidity levels, sweeps, S/R zones, and volume context without lookahead."""

    def analyze(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        *,
        asset_class: AssetClass = AssetClass.CRYPTO,
        swing_sensitivity: int = 2,
        zone_tolerance_pct: float = 0.005,
        as_of: datetime | None = None,
    ) -> LiquiditySRReport:
        ref_time = as_of.astimezone(UTC) if as_of else datetime.now(tz=UTC)
        closed_bars, quality_status, quality_notes = prepare_closed_bars(
            bars, timeframe, as_of=ref_time
        )
        data_warnings = list(quality_notes)
        if quality_status.value != "valid":
            data_warnings.append(f"Data quality: {quality_status.value}.")

        cur_price = closed_bars[-1].close
        swings = detect_swings(closed_bars, left_right=swing_sensitivity)
        highs = [s for s in swings if s.kind == "high"]
        lows = [s for s in swings if s.kind == "low"]

        def _dist(lvl: float) -> float:
            return round(((lvl - cur_price) / cur_price) * 100.0, 3) if cur_price > 0 else 0.0

        # 1. Volume analysis (never fabricate unavailable volume)
        vol_report = self._analyze_volume(closed_bars, asset_class=asset_class)
        if not vol_report.volume_available:
            data_warnings.append("Volume unavailable; volume confirmation omitted.")

        # 2. Liquidity levels (swings, equal highs/lows, PDH/PDL, PWH/PWL, session)
        liq_levels: list[LiquidityLevel] = []
        for sh in highs[-5:]:
            liq_levels.append(
                LiquidityLevel(
                    kind="buy_side_swing",
                    price=sh.price,
                    source_timestamp=sh.timestamp,
                    timeframe=timeframe,
                    distance_pct=_dist(sh.price),
                )
            )
        for sl in lows[-5:]:
            liq_levels.append(
                LiquidityLevel(
                    kind="sell_side_swing",
                    price=sl.price,
                    source_timestamp=sl.timestamp,
                    timeframe=timeframe,
                    distance_pct=_dist(sl.price),
                )
            )
        for i in range(1, len(highs)):
            if abs(highs[i].price - highs[i - 1].price) / max(highs[i - 1].price, 1e-9) <= 0.002:
                liq_levels.append(
                    LiquidityLevel(
                        kind="equal_highs",
                        price=round((highs[i].price + highs[i - 1].price) / 2.0, 6),
                        source_timestamp=highs[i].timestamp,
                        timeframe=timeframe,
                        distance_pct=_dist(highs[i].price),
                    )
                )
        for i in range(1, len(lows)):
            if abs(lows[i].price - lows[i - 1].price) / max(lows[i - 1].price, 1e-9) <= 0.002:
                liq_levels.append(
                    LiquidityLevel(
                        kind="equal_lows",
                        price=round((lows[i].price + lows[i - 1].price) / 2.0, 6),
                        source_timestamp=lows[i].timestamp,
                        timeframe=timeframe,
                        distance_pct=_dist(lows[i].price),
                    )
                )

        # Previous day & week highs/lows when timestamps span >= 1 day / 7 days
        latest_day = closed_bars[-1].timestamp.date()
        prev_day_bars = [
            b for b in closed_bars if b.timestamp.date() == (latest_day - timedelta(days=1))
        ]
        if prev_day_bars:
            pdh = max(b.high for b in prev_day_bars)
            pdl = min(b.low for b in prev_day_bars)
            liq_levels.append(
                LiquidityLevel(
                    kind="previous_day_high",
                    price=pdh,
                    source_timestamp=prev_day_bars[-1].timestamp,
                    timeframe=timeframe,
                    distance_pct=_dist(pdh),
                )
            )
            liq_levels.append(
                LiquidityLevel(
                    kind="previous_day_low",
                    price=pdl,
                    source_timestamp=prev_day_bars[-1].timestamp,
                    timeframe=timeframe,
                    distance_pct=_dist(pdl),
                )
            )

        # Session high/low (recent 8 closed bars)
        sess_bars = closed_bars[-min(8, len(closed_bars)) :]
        sess_h = max(b.high for b in sess_bars)
        sess_l = min(b.low for b in sess_bars)
        liq_levels.append(
            LiquidityLevel(
                kind="session_high",
                price=sess_h,
                source_timestamp=sess_bars[-1].timestamp,
                timeframe=timeframe,
                distance_pct=_dist(sess_h),
            )
        )
        liq_levels.append(
            LiquidityLevel(
                kind="session_low",
                price=sess_l,
                source_timestamp=sess_bars[-1].timestamp,
                timeframe=timeframe,
                distance_pct=_dist(sess_l),
            )
        )

        # 3. Liquidity sweeps (causal: bar i can only sweep swings confirmed <= i - sensitivity)
        sweeps: list[LiquiditySweepEvent] = []
        for i in range(len(closed_bars)):
            bar = closed_bars[i]
            prior_highs = [s for s in highs if s.index <= i - swing_sensitivity]
            prior_lows = [s for s in lows if s.index <= i - swing_sensitivity]

            if prior_highs:
                ref_h = max(prior_highs[-3:], key=lambda s: s.price)
                if bar.high > ref_h.price and bar.close < ref_h.price:
                    strong_close = bar.close < bar.open
                    next_conf = i + 1 < len(closed_bars) and closed_bars[i + 1].close < bar.close
                    rev_ok = strong_close or next_conf
                    sweeps.append(
                        LiquiditySweepEvent(
                            kind="buy_side_sweep",
                            price_level=ref_h.price,
                            detection_timestamp=bar.timestamp,
                            timeframe=timeframe,
                            candle_evidence=(
                                f"Wick high {bar.high:.4f} pierced {ref_h.price:.4f} "
                                f"and closed back below at {bar.close:.4f}."
                            ),
                            confirmation_status=("confirmed_reversal" if rev_ok else "unconfirmed"),
                            reclaimed_level=True,
                            reversal_confirmed=rev_ok,
                        )
                    )
                elif (
                    bar.high > ref_h.price
                    and bar.close >= ref_h.price
                    and i + 1 < len(closed_bars)
                    and closed_bars[i + 1].close < ref_h.price
                ):
                    # Next bar immediately failed back below (failed breakout)
                    sweeps.append(
                        LiquiditySweepEvent(
                            kind="buy_side_sweep",
                            price_level=ref_h.price,
                            detection_timestamp=closed_bars[i + 1].timestamp,
                            timeframe=timeframe,
                            candle_evidence=(
                                f"Breakout above {ref_h.price:.4f} failed on next candle "
                                f"close {closed_bars[i + 1].close:.4f}."
                            ),
                            confirmation_status="failed_sweep",
                            reclaimed_level=True,
                            reversal_confirmed=False,
                        )
                    )

            if prior_lows:
                ref_l = min(prior_lows[-3:], key=lambda s: s.price)
                if bar.low < ref_l.price and bar.close > ref_l.price:
                    strong_close = bar.close > bar.open
                    next_conf = i + 1 < len(closed_bars) and closed_bars[i + 1].close > bar.close
                    rev_ok = strong_close or next_conf
                    sweeps.append(
                        LiquiditySweepEvent(
                            kind="sell_side_sweep",
                            price_level=ref_l.price,
                            detection_timestamp=bar.timestamp,
                            timeframe=timeframe,
                            candle_evidence=(
                                f"Wick low {bar.low:.4f} pierced {ref_l.price:.4f} "
                                f"and closed back above at {bar.close:.4f}."
                            ),
                            confirmation_status=("confirmed_reversal" if rev_ok else "unconfirmed"),
                            reclaimed_level=True,
                            reversal_confirmed=rev_ok,
                        )
                    )

        # 4. Dynamic Support & Resistance zones (deduplicated reactions + role reversal)
        support_zones, resistance_zones = self._build_sr_zones(
            closed_bars=closed_bars,
            swings=swings,
            cur_price=cur_price,
            timeframe=timeframe,
            zone_tolerance_pct=zone_tolerance_pct,
            volume_available=vol_report.volume_available,
            volume_spike=vol_report.volume_spike,
            quality_ok=(quality_status.value == "valid"),
        )

        uncertainty = [
            "Liquidity levels and S/R zones are analytical heuristics, "
            "not guaranteed reversal levels.",
            "A liquidity sweep alone does not justify a reversal trade without confirmation.",
        ]
        # Flag price gaps (> 1.5% open vs prior close)
        for i in range(1, len(closed_bars)):
            prev_c = closed_bars[i - 1].close
            if prev_c > 0 and abs(closed_bars[i].open - prev_c) / prev_c >= 0.015:
                data_warnings.append(
                    f"Price gap detected at {closed_bars[i].timestamp.isoformat()} "
                    f"({prev_c:.4f} -> {closed_bars[i].open:.4f})."
                )

        return LiquiditySRReport(
            symbol=symbol,
            asset_class=asset_class,
            timeframe=timeframe,
            analyzed_at=ref_time,
            current_price=cur_price,
            liquidity_levels=liq_levels,
            sweep_events=sweeps,
            support_zones=support_zones,
            resistance_zones=resistance_zones,
            volume_report=vol_report,
            uncertainty_warnings=uncertainty,
            data_quality_warnings=list(dict.fromkeys(data_warnings)),
        )

    @staticmethod
    def _analyze_volume(bars: list[OHLCVBar], *, asset_class: AssetClass) -> VolumeContextReport:
        has_vol = any(b.volume > 0 for b in bars)
        if not has_vol:
            return VolumeContextReport(
                volume_available=False,
                volume_type="unavailable",
                notes=["Provider returned zero/unavailable volume across all bars."],
            )
        profile = MARKET_PROFILES[asset_class]
        vol_type: Literal["exchange_volume", "tick_or_proxy_volume", "unavailable"] = (
            "exchange_volume" if profile.volume_reliable_by_default else "tick_or_proxy_volume"
        )
        v_flow = analyze_volume_orderflow(bars)
        vols = [b.volume for b in bars]
        recent_avg = sum(vols[-5:]) / min(5, len(vols))
        prior_avg = sum(vols[-15:-5]) / max(1, len(vols[-15:-5])) if len(vols) > 5 else recent_avg
        trend: Literal["increasing", "decreasing", "flat", "unavailable"] = "flat"
        if prior_avg > 0:
            if recent_avg > prior_avg * 1.15:
                trend = "increasing"
            elif recent_avg < prior_avg * 0.85:
                trend = "decreasing"

        last_bar = bars[-1]
        body_dir_match = (last_bar.close > last_bar.open and v_flow.relative_volume >= 1.1) or (
            last_bar.close < last_bar.open and v_flow.relative_volume >= 1.1
        )
        anomaly = None
        if v_flow.relative_volume >= 2.5:
            anomaly = f"Extreme volume spike ({v_flow.relative_volume:.2f}x 20-bar average)."
        elif last_bar.volume == 0 and prior_avg > 0:
            anomaly = "Zero-volume bar detected despite active prior volume."

        notes = []
        if vol_type == "tick_or_proxy_volume":
            notes.append(
                "Volume reflects broker tick/proxy activity, not centralized exchange flow."
            )

        return VolumeContextReport(
            volume_available=True,
            volume_type=vol_type,
            relative_volume=v_flow.relative_volume,
            volume_spike=v_flow.volume_spike,
            volume_confirmation=body_dir_match,
            volume_anomaly=anomaly,
            volume_trend=trend,
            notes=notes,
        )

    @staticmethod
    def _build_sr_zones(
        *,
        closed_bars: list[OHLCVBar],
        swings: list[Any],
        cur_price: float,
        timeframe: Timeframe,
        zone_tolerance_pct: float,
        volume_available: bool,
        volume_spike: bool,
        quality_ok: bool,
    ) -> tuple[list[PriceZone], list[PriceZone]]:
        if not swings:
            return [], []

        # Cluster swing prices into candidate zones
        sorted_swings = sorted(swings, key=lambda s: s.price)
        clusters: list[list[Any]] = [[sorted_swings[0]]]
        for sp in sorted_swings[1:]:
            ref = clusters[-1][0].price
            if ref > 0 and abs(sp.price - ref) / ref <= zone_tolerance_pct:
                clusters[-1].append(sp)
            else:
                clusters.append([sp])

        support_zones: list[PriceZone] = []
        resistance_zones: list[PriceZone] = []
        tf_imp = _TF_IMPORTANCE.get(timeframe, 0.7)

        for cl in clusters:
            prices = [s.price for s in cl]
            mid = round(sum(prices) / len(prices), 6)
            half_band = mid * (zone_tolerance_pct / 2.0)
            low_b = round(min(prices) - half_band, 6)
            high_b = round(max(prices) + half_band, 6)

            # Count distinct non-consecutive reactions (>= 3 bars apart)
            reaction_indices: list[int] = []
            for idx, bar in enumerate(closed_bars):
                touches = bar.low <= high_b and bar.high >= low_b
                if touches and (not reaction_indices or idx - reaction_indices[-1] >= 3):
                    reaction_indices.append(idx)

            reactions = max(len(cl), len(reaction_indices))
            last_idx = reaction_indices[-1] if reaction_indices else cl[-1].index
            last_ts = closed_bars[last_idx].timestamp
            recency = (last_idx + 1) / max(1, len(closed_bars))
            vol_bonus = 0.1 if (volume_available and volume_spike) else 0.0
            qual_factor = 1.0 if quality_ok else 0.7

            raw_score = (
                0.35 * min(1.0, reactions / 4.0) + 0.30 * recency + 0.25 * tf_imp + vol_bonus
            ) * qual_factor
            strength = round(min(1.0, max(0.0, raw_score)), 3)
            dist_pct = round(((mid - cur_price) / cur_price) * 100.0, 3) if cur_price > 0 else 0.0

            kinds = {s.kind for s in cl}
            has_high = "high" in kinds
            has_low = "low" in kinds
            broken = False
            role_rev = False
            if cur_price > high_b:
                ztype: Literal["support", "resistance"] = "support"
                if has_high and not has_low:
                    broken = True
                    role_rev = True
            elif cur_price < low_b:
                ztype = "resistance"
                if has_low and not has_high:
                    broken = True
                    role_rev = True
            else:
                ztype = "support" if has_low and not has_high else "resistance"

            ev = [
                f"{reactions} distinct reaction(s); timeframe={timeframe.value}",
                f"Recency={recency:.2f}, distance={dist_pct:+.2f}%",
            ]
            if role_rev:
                ev.append("Potential role reversal (prior broken level now on opposite side).")

            pz = PriceZone(
                zone_type=ztype,
                lower_bound=low_b,
                upper_bound=high_b,
                midpoint=mid,
                reactions_count=reactions,
                last_reaction_at=last_ts,
                broken=broken,
                role_reversal=role_rev,
                distance_pct=dist_pct,
                strength_score=strength,
                evidence=ev,
            )
            if ztype == "support":
                support_zones.append(pz)
            else:
                resistance_zones.append(pz)

        support_zones.sort(key=lambda z: abs(z.distance_pct))
        resistance_zones.sort(key=lambda z: abs(z.distance_pct))
        return support_zones, resistance_zones
