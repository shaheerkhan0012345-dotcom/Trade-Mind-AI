"""Phase 18.5: Advanced Market Regime Detection and Strategy Intelligence Engine."""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, OHLCVBar, SignalDirection, Timeframe
from trademind.intelligence.analysis.advanced_price_action import (
    AdvancedPriceActionAnalyzer,
    AdvancedPriceActionReport,
)
from trademind.intelligence.analysis.liquidity_sr import (
    LiquiditySRAnalyzer,
    LiquiditySRReport,
)
from trademind.intelligence.analysis.market_structure import (
    AdvancedMarketStructureAnalyzer,
    AdvancedMarketStructureReport,
    TrendClassification,
)
from trademind.intelligence.indicators.engine import IndicatorEngine
from trademind.intelligence.market_data.markets import MARKET_PROFILES
from trademind.intelligence.strategy.catalog import STRATEGY_CATALOG
from trademind.intelligence.strategy.schemas import TradeDecision

if TYPE_CHECKING:
    from trademind.intelligence.signals.schemas import RiskPolicy


class DetailedMarketRegime(StrEnum):
    """Granular market regime classifications for strategy selection."""

    TRENDING_BULLISH = "trending_bullish"
    TRENDING_BEARISH = "trending_bearish"
    SIDEWAYS = "sideways"
    HIGH_VOLATILITY = "high_volatility"
    LOW_VOLATILITY = "low_volatility"
    BREAKOUT_CONDITIONS = "breakout_conditions"
    UNCERTAIN_OR_UNSTABLE = "uncertain_or_unstable"


class RegimeFeatures(BaseModel):
    """Measurable multi-feature inputs used for market regime classification."""

    adx: float | None = None
    atr: float | None = None
    normalized_atr_pct: float | None = None
    ema_fast: float | None = None
    ema_slow: float | None = None
    ma_structure: str = "unavailable"
    price_range_pct: float | None = None
    trend_strength: float = Field(default=0.0, ge=0.0, le=1.0)
    volatility_change_ratio: float | None = None
    volume_ratio: float | None = None
    bb_width_pct: float | None = None
    structure_trend: str = "uncertain"


class MarketRegimeAssessment(BaseModel):
    """Structured output from multi-feature market regime detection."""

    primary_regime: DetailedMarketRegime
    secondary_regimes: list[DetailedMarketRegime] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    features: RegimeFeatures
    evidence: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class StrategyRegistryEntry(BaseModel):
    """Central registry metadata for a trading strategy."""

    strategy_id: str
    version: str = "1.0.0"
    name: str
    category: str
    correlation_group: str
    supported_markets: list[AssetClass]
    supported_instruments: list[str] = Field(default_factory=list)
    supported_timeframes: list[Timeframe]
    required_indicators: list[str]
    required_data: list[str]
    suitable_regimes: list[DetailedMarketRegime]
    entry_conditions: list[str]
    exit_conditions: list[str]
    invalidating_conditions: list[str]
    known_limitations: list[str]
    requires_reliable_volume: bool = False
    min_bars: int = 50


def _build_registry() -> dict[str, StrategyRegistryEntry]:
    """Build the Phase 18.5 central strategy registry reusing STRATEGY_CATALOG."""
    all_tf = list(Timeframe)
    intraday_swing_tf = [
        Timeframe.M15,
        Timeframe.M30,
        Timeframe.H1,
        Timeframe.H4,
        Timeframe.D1,
        Timeframe.W1,
    ]
    tf_map: dict[str, list[Timeframe]] = {
        "trend_following": intraday_swing_tf,
        "pullback_trading": intraday_swing_tf,
        "momentum_continuation": intraday_swing_tf,
        "range_trading": all_tf,
        "mean_reversion": all_tf,
        "volatility_breakout": intraday_swing_tf,
    }
    corr_map = {
        "trend_following": "trend_momentum",
        "pullback_trading": "trend_momentum",
        "momentum_continuation": "trend_momentum",
        "range_trading": "mean_reversion_range",
        "mean_reversion": "mean_reversion_range",
        "volatility_breakout": "breakout_volatility",
    }
    regimes_map = {
        "trend_following": [
            DetailedMarketRegime.TRENDING_BULLISH,
            DetailedMarketRegime.TRENDING_BEARISH,
        ],
        "pullback_trading": [
            DetailedMarketRegime.TRENDING_BULLISH,
            DetailedMarketRegime.TRENDING_BEARISH,
        ],
        "momentum_continuation": [
            DetailedMarketRegime.TRENDING_BULLISH,
            DetailedMarketRegime.TRENDING_BEARISH,
            DetailedMarketRegime.BREAKOUT_CONDITIONS,
        ],
        "range_trading": [
            DetailedMarketRegime.SIDEWAYS,
            DetailedMarketRegime.LOW_VOLATILITY,
        ],
        "mean_reversion": [
            DetailedMarketRegime.SIDEWAYS,
            DetailedMarketRegime.LOW_VOLATILITY,
        ],
        "volatility_breakout": [
            DetailedMarketRegime.BREAKOUT_CONDITIONS,
            DetailedMarketRegime.HIGH_VOLATILITY,
            DetailedMarketRegime.LOW_VOLATILITY,
        ],
    }
    indicators_map = {
        "trend_following": ["ema_12", "ema_26", "sma_50", "adx_14", "atr_14"],
        "pullback_trading": ["ema_12", "ema_26", "sma_20", "rsi_14", "atr_14"],
        "momentum_continuation": ["ema_12", "macd_hist", "rsi_14", "atr_14"],
        "range_trading": ["adx_14", "rsi_14", "bb_upper", "bb_lower", "atr_14"],
        "mean_reversion": ["bb_upper", "bb_lower", "bb_middle", "rsi_14", "atr_14"],
        "volatility_breakout": ["bb_upper", "bb_lower", "atr_14", "adx_14"],
    }

    registry: dict[str, StrategyRegistryEntry] = {}
    for key, base in STRATEGY_CATALOG.items():
        req_data = ["ohlcv"]
        if base.requires_reliable_volume:
            req_data.append("reliable_volume")
        registry[key] = StrategyRegistryEntry(
            strategy_id=key,
            version="1.0.0",
            name=base.name,
            category=base.category,
            correlation_group=corr_map[key],
            supported_markets=list(base.supported_markets),
            supported_instruments=[],
            supported_timeframes=tf_map[key],
            required_indicators=indicators_map[key],
            required_data=req_data,
            suitable_regimes=regimes_map[key],
            entry_conditions=list(base.entry_conditions),
            exit_conditions=list(base.exit_conditions),
            invalidating_conditions=list(base.risk_constraints),
            known_limitations=list(base.known_limitations),
            requires_reliable_volume=base.requires_reliable_volume,
            min_bars=50,
        )

    registry["sr_reaction"] = StrategyRegistryEntry(
        strategy_id="sr_reaction",
        version="1.0.0",
        name="sr_reaction",
        category="Support / Resistance & Liquidity",
        correlation_group="structure_liquidity",
        supported_markets=list(AssetClass),
        supported_instruments=[],
        supported_timeframes=intraday_swing_tf,
        required_indicators=["atr_14", "rsi_14"],
        required_data=["ohlcv", "support_resistance_zones"],
        suitable_regimes=[
            DetailedMarketRegime.SIDEWAYS,
            DetailedMarketRegime.LOW_VOLATILITY,
            DetailedMarketRegime.TRENDING_BULLISH,
            DetailedMarketRegime.TRENDING_BEARISH,
        ],
        entry_conditions=[
            "Price reacts cleanly at a multi-touch support or resistance zone.",
            "Rejection candle or structure confirmation aligns with zone reaction.",
        ],
        exit_conditions=[
            "Opposite S/R zone or minimum 1.5x risk-to-reward target.",
        ],
        invalidating_conditions=[
            "Decisive close through the support/resistance zone.",
            "Event blackout or low-liquidity session.",
        ],
        known_limitations=[
            "Repeatedly tested zones eventually break under sustained order flow.",
        ],
        requires_reliable_volume=False,
        min_bars=50,
    )

    registry["liquidity_sweep_reversal"] = StrategyRegistryEntry(
        strategy_id="liquidity_sweep_reversal",
        version="1.0.0",
        name="liquidity_sweep_reversal",
        category="Support / Resistance & Liquidity",
        correlation_group="structure_liquidity",
        supported_markets=[
            AssetClass.CRYPTO,
            AssetClass.FOREX,
            AssetClass.EQUITY,
            AssetClass.COMMODITY,
        ],
        supported_instruments=[],
        supported_timeframes=intraday_swing_tf,
        required_indicators=["atr_14", "rsi_14"],
        required_data=["ohlcv", "liquidity_sweeps"],
        suitable_regimes=[
            DetailedMarketRegime.SIDEWAYS,
            DetailedMarketRegime.HIGH_VOLATILITY,
            DetailedMarketRegime.TRENDING_BULLISH,
            DetailedMarketRegime.TRENDING_BEARISH,
        ],
        entry_conditions=[
            "Recent buy-side or sell-side liquidity sweep followed by level reclaim.",
            "Reversal candle confirmation after sweep without sustained breakout.",
        ],
        exit_conditions=[
            "Opposing liquidity pool or 2.0x risk target.",
        ],
        invalidating_conditions=[
            "Unconfirmed sweep without price reclaim (trend continuation).",
            "High-impact macro news release.",
        ],
        known_limitations=[
            "Wick-based sweeps are analytical areas, not proof of resting institutional orders.",
        ],
        requires_reliable_volume=False,
        min_bars=50,
    )
    return registry


ADVANCED_STRATEGY_REGISTRY: dict[str, StrategyRegistryEntry] = _build_registry()


class StrategySetupEvaluation(BaseModel):
    """Detailed evaluation outcome for a single registered strategy."""

    strategy_id: str
    version: str
    correlation_group: str
    eligible: bool
    selected: bool
    direction: TradeDecision = TradeDecision.NO_TRADE
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    risk_reward_ratio: float | None = None
    stop_loss_logic: str = ""
    target_logic: str = ""
    entry_conditions_met: list[str] = Field(default_factory=list)
    invalidating_conditions: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    missing_inputs: list[str] = Field(default_factory=list)
    rejection_reasons: list[str] = Field(default_factory=list)
    correlated_duplicate_of: str | None = None


class AdvancedStrategyReport(BaseModel):
    """Complete Phase 18.5 regime + strategy selection + conflict/risk evaluation report."""

    symbol: str
    asset_class: AssetClass
    timeframe: Timeframe
    regime: MarketRegimeAssessment
    selected_strategy_id: str | None = None
    selected_strategy_version: str | None = None
    final_decision: TradeDecision = TradeDecision.NO_TRADE
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    risk_reward_ratio: float | None = None
    independent_supporting_strategies: list[str] = Field(default_factory=list)
    correlated_strategies_deduplicated: list[str] = Field(default_factory=list)
    conflict_detected: bool = False
    decision_reasons: list[str] = Field(default_factory=list)
    evaluations: list[StrategySetupEvaluation] = Field(default_factory=list)


class MarketRegimeDetector:
    """Multi-feature market regime detector combining trend, structure, volatility, and volume."""

    def __init__(self) -> None:
        self._indicator_engine = IndicatorEngine()
        self._structure_analyzer = AdvancedMarketStructureAnalyzer()

    def detect(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        *,
        asset_class: AssetClass = AssetClass.CRYPTO,
        has_reliable_volume: bool | None = None,
        as_of: datetime | None = None,
        precomputed_ind: Mapping[str, float] | None = None,
        precomputed_structure: AdvancedMarketStructureReport | None = None,
    ) -> MarketRegimeAssessment:
        """Classify the current market regime using multiple independent features."""
        if len(bars) < 30:
            return MarketRegimeAssessment(
                primary_regime=DetailedMarketRegime.UNCERTAIN_OR_UNSTABLE,
                confidence=0.2,
                features=RegimeFeatures(),
                evidence=[],
                warnings=[
                    f"Insufficient bars ({len(bars)} < 30) for reliable regime detection.",
                ],
            )

        last_close = bars[-1].close
        if not math.isfinite(last_close) or last_close <= 0:
            return MarketRegimeAssessment(
                primary_regime=DetailedMarketRegime.UNCERTAIN_OR_UNSTABLE,
                confidence=0.1,
                features=RegimeFeatures(),
                evidence=[],
                warnings=["Latest close price is invalid or non-positive."],
            )

        profile = MARKET_PROFILES[asset_class]
        vol_reliable = (
            profile.volume_reliable_by_default
            if has_reliable_volume is None
            else has_reliable_volume
        )

        ind = (
            precomputed_ind
            if precomputed_ind is not None
            else self._indicator_engine.compute(bars).values
        )
        structure = (
            precomputed_structure
            if precomputed_structure is not None
            else self._structure_analyzer.analyze(
                symbol,
                timeframe,
                bars,
                sensitivity=2,
                as_of=as_of,
            )
        )

        adx = ind.get("adx_14")
        atr = ind.get("atr_14")
        ema_fast = ind.get("ema_12")
        ema_slow = ind.get("ema_26")
        bb_upper = ind.get("bb_upper")
        bb_lower = ind.get("bb_lower")
        bb_middle = ind.get("bb_middle")

        natr_pct = (atr / last_close * 100.0) if (atr is not None and atr > 0) else None
        bb_width_pct = (
            ((bb_upper - bb_lower) / bb_middle * 100.0)
            if (bb_upper is not None and bb_lower is not None and bb_middle and bb_middle > 0)
            else None
        )

        ma_structure = "unavailable"
        ema_sep_pct = 0.0
        if ema_fast is not None and ema_slow is not None and last_close > 0:
            ema_sep_pct = abs(ema_fast - ema_slow) / last_close * 100.0
            if last_close > ema_fast > ema_slow and ema_sep_pct >= 0.15:
                ma_structure = "bullish_aligned"
            elif last_close < ema_fast < ema_slow and ema_sep_pct >= 0.15:
                ma_structure = "bearish_aligned"
            else:
                ma_structure = "flat_or_mixed"

        recent_window = bars[-20:]
        recent_high = max(b.high for b in recent_window)
        recent_low = min(b.low for b in recent_window)
        price_range_pct = (recent_high - recent_low) / last_close * 100.0

        # Volatility change ratio: recent 5-bar mean true range vs prior 20-bar mean true range
        vol_change_ratio: float | None = None
        if len(bars) >= 26:
            trs: list[float] = []
            for idx in range(len(bars) - 25, len(bars)):
                cur = bars[idx]
                prev_c = bars[idx - 1].close
                tr = max(cur.high - cur.low, abs(cur.high - prev_c), abs(cur.low - prev_c))
                trs.append(tr)
            prior_tr = sum(trs[:20]) / 20.0
            recent_tr = sum(trs[20:]) / 5.0
            if prior_tr > 0:
                vol_change_ratio = recent_tr / prior_tr

        volume_ratio: float | None = None
        if vol_reliable:
            vol_window = [b.volume for b in bars[-21:-1] if b.volume > 0]
            if len(vol_window) >= 10 and bars[-1].volume > 0:
                avg_vol = sum(vol_window) / len(vol_window)
                if avg_vol > 0:
                    volume_ratio = bars[-1].volume / avg_vol

        # Composite trend strength (0.0 - 1.0) from ADX + MA alignment + structure
        adx_score = min(1.0, max(0.0, ((adx or 0.0) - 15.0) / 25.0))
        ma_score = 1.0 if ma_structure in {"bullish_aligned", "bearish_aligned"} else 0.25
        struct_dir = structure.current_trend
        struct_score = 0.0
        if struct_dir in {
            TrendClassification.STRONG_BULLISH,
            TrendClassification.STRONG_BEARISH,
        }:
            struct_score = 1.0
        elif struct_dir in {TrendClassification.BULLISH, TrendClassification.BEARISH}:
            struct_score = 0.8
        elif struct_dir in {
            TrendClassification.WEAK_BULLISH,
            TrendClassification.WEAK_BEARISH,
        }:
            struct_score = 0.55
        elif struct_dir == TrendClassification.SIDEWAYS_RANGING:
            struct_score = 0.15

        trend_strength = round(min(1.0, 0.4 * adx_score + 0.3 * ma_score + 0.3 * struct_score), 4)

        features = RegimeFeatures(
            adx=round(adx, 4) if adx is not None else None,
            atr=round(atr, 6) if atr is not None else None,
            normalized_atr_pct=round(natr_pct, 4) if natr_pct is not None else None,
            ema_fast=round(ema_fast, 6) if ema_fast is not None else None,
            ema_slow=round(ema_slow, 6) if ema_slow is not None else None,
            ma_structure=ma_structure,
            price_range_pct=round(price_range_pct, 4),
            trend_strength=trend_strength,
            volatility_change_ratio=(
                round(vol_change_ratio, 4) if vol_change_ratio is not None else None
            ),
            volume_ratio=round(volume_ratio, 4) if volume_ratio is not None else None,
            bb_width_pct=round(bb_width_pct, 4) if bb_width_pct is not None else None,
            structure_trend=struct_dir.value,
        )

        prior_19_high = max(b.high for b in bars[-20:-1])
        prior_19_low = min(b.low for b in bars[-20:-1])
        broke_range = last_close > prior_19_high or last_close < prior_19_low

        evidence: list[str] = []
        warnings: list[str] = []
        secondary: list[DetailedMarketRegime] = []

        if natr_pct is not None:
            evidence.append(f"Normalized ATR(14): {natr_pct:.2f}%")
        if adx is not None:
            evidence.append(f"ADX(14): {adx:.1f}")
        evidence.append(f"MA structure: {ma_structure}; Market structure: {struct_dir.value}")
        if vol_change_ratio is not None:
            evidence.append(f"Volatility change ratio (5v20 TR): {vol_change_ratio:.2f}x")
        if volume_ratio is not None:
            evidence.append(f"Volume ratio: {volume_ratio:.2f}x")
        elif not vol_reliable:
            warnings.append(f"Volume omitted or unreliable for {asset_class.value}.")

        is_bullish_struct = struct_dir in {
            TrendClassification.STRONG_BULLISH,
            TrendClassification.BULLISH,
            TrendClassification.WEAK_BULLISH,
        }
        is_bearish_struct = struct_dir in {
            TrendClassification.STRONG_BEARISH,
            TrendClassification.BEARISH,
            TrendClassification.WEAK_BEARISH,
        }

        # Check breakout first: range break + volatility expansion (+ volume if available)
        if broke_range and vol_change_ratio is not None and vol_change_ratio >= 1.3:
            vol_ok = volume_ratio is None or volume_ratio >= 1.15
            if vol_ok:
                primary = DetailedMarketRegime.BREAKOUT_CONDITIONS
                if natr_pct is not None and natr_pct >= 3.0:
                    secondary.append(DetailedMarketRegime.HIGH_VOLATILITY)
                evidence.append("Price closed outside prior 19-bar range with expanding TR.")
                return MarketRegimeAssessment(
                    primary_regime=primary,
                    secondary_regimes=secondary,
                    confidence=0.78,
                    features=features,
                    evidence=evidence,
                    warnings=warnings,
                )

        # Extreme volatility / unstable check
        if natr_pct is not None and natr_pct >= 3.5:
            if (
                struct_dir == TrendClassification.UNCERTAIN
                or (ma_structure == "bullish_aligned" and is_bearish_struct)
                or (ma_structure == "bearish_aligned" and is_bullish_struct)
            ):
                warnings.append("High volatility paired with conflicting trend/structure.")
                return MarketRegimeAssessment(
                    primary_regime=DetailedMarketRegime.UNCERTAIN_OR_UNSTABLE,
                    secondary_regimes=[DetailedMarketRegime.HIGH_VOLATILITY],
                    confidence=0.55,
                    features=features,
                    evidence=evidence,
                    warnings=warnings,
                )
            return MarketRegimeAssessment(
                primary_regime=DetailedMarketRegime.HIGH_VOLATILITY,
                secondary_regimes=secondary,
                confidence=0.80,
                features=features,
                evidence=evidence,
                warnings=warnings,
            )

        if (
            vol_change_ratio is not None
            and vol_change_ratio >= 1.8
            and natr_pct
            and natr_pct >= 2.0
        ):
            return MarketRegimeAssessment(
                primary_regime=DetailedMarketRegime.HIGH_VOLATILITY,
                secondary_regimes=secondary,
                confidence=0.72,
                features=features,
                evidence=evidence,
                warnings=warnings,
            )

        # Trending bullish / bearish (requires multi-feature agreement)
        if (
            adx is not None
            and adx >= 22.0
            and ma_structure == "bullish_aligned"
            and not is_bearish_struct
            and (is_bullish_struct or trend_strength >= 0.55)
        ):
            return MarketRegimeAssessment(
                primary_regime=DetailedMarketRegime.TRENDING_BULLISH,
                secondary_regimes=secondary,
                confidence=min(0.92, round(0.55 + 0.35 * trend_strength, 2)),
                features=features,
                evidence=evidence,
                warnings=warnings,
            )

        if (
            adx is not None
            and adx >= 22.0
            and ma_structure == "bearish_aligned"
            and not is_bullish_struct
            and (is_bearish_struct or trend_strength >= 0.55)
        ):
            return MarketRegimeAssessment(
                primary_regime=DetailedMarketRegime.TRENDING_BEARISH,
                secondary_regimes=secondary,
                confidence=min(0.92, round(0.55 + 0.35 * trend_strength, 2)),
                features=features,
                evidence=evidence,
                warnings=warnings,
            )

        # Low volatility vs sideways
        if (
            natr_pct is not None
            and natr_pct <= 0.85
            and (bb_width_pct is None or bb_width_pct <= 2.8)
            and (
                (adx is None or adx < 22.0)
                or (ma_structure == "flat_or_mixed" and price_range_pct <= 2.5)
            )
        ):
            return MarketRegimeAssessment(
                primary_regime=DetailedMarketRegime.LOW_VOLATILITY,
                secondary_regimes=[DetailedMarketRegime.SIDEWAYS],
                confidence=0.74,
                features=features,
                evidence=evidence,
                warnings=warnings,
            )

        if (adx is None or adx < 22.0) and (
            ma_structure == "flat_or_mixed" or struct_dir == TrendClassification.SIDEWAYS_RANGING
        ):
            return MarketRegimeAssessment(
                primary_regime=DetailedMarketRegime.SIDEWAYS,
                secondary_regimes=secondary,
                confidence=0.72,
                features=features,
                evidence=evidence,
                warnings=warnings,
            )

        warnings.append("Indicators and market structure do not agree cleanly.")
        return MarketRegimeAssessment(
            primary_regime=DetailedMarketRegime.UNCERTAIN_OR_UNSTABLE,
            secondary_regimes=secondary,
            confidence=0.45,
            features=features,
            evidence=evidence,
            warnings=warnings,
        )


class AdvancedStrategyEngine:
    """Selects, evaluates, deduplicates, and risk-validates registered strategies."""

    def __init__(
        self,
        registry: dict[str, StrategyRegistryEntry] | None = None,
    ) -> None:
        self._registry = registry or ADVANCED_STRATEGY_REGISTRY
        self._regime_detector = MarketRegimeDetector()
        self._indicator_engine = IndicatorEngine()
        self._structure_analyzer = AdvancedMarketStructureAnalyzer()
        self._liquidity_analyzer = LiquiditySRAnalyzer()
        self._pa_analyzer = AdvancedPriceActionAnalyzer()

    def evaluate(
        self,
        symbol: str,
        asset_class: AssetClass,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        *,
        risk_policy: RiskPolicy | None = None,
        reference_price: float | None = None,
        htf_bias: SignalDirection | None = None,
        event_blackout_active: bool = False,
        low_liquidity: bool = False,
        has_reliable_volume: bool | None = None,
        as_of: datetime | None = None,
        strategy_ids: set[str] | None = None,
        precomputed_regime: MarketRegimeAssessment | None = None,
        precomputed_ind: Mapping[str, float] | None = None,
        precomputed_structure: AdvancedMarketStructureReport | None = None,
        precomputed_liq_sr: LiquiditySRReport | None = None,
        precomputed_pa: AdvancedPriceActionReport | None = None,
    ) -> AdvancedStrategyReport:
        """Run regime detection, strategy selection, conflict detection, and risk checks."""
        if risk_policy is None:
            from trademind.intelligence.signals.schemas import RiskPolicy

            policy = RiskPolicy()
        else:
            policy = risk_policy
        profile = MARKET_PROFILES[asset_class]
        vol_reliable = (
            profile.volume_reliable_by_default
            if has_reliable_volume is None
            else has_reliable_volume
        )

        ind_vals: Mapping[str, float] = (
            precomputed_ind
            if precomputed_ind is not None
            else (self._indicator_engine.compute(bars).values if len(bars) >= 30 else {})
        )
        structure = (
            precomputed_structure
            if precomputed_structure is not None
            else self._structure_analyzer.analyze(symbol, timeframe, bars, as_of=as_of)
        )
        regime = (
            precomputed_regime
            if precomputed_regime is not None
            else self._regime_detector.detect(
                symbol,
                timeframe,
                bars,
                asset_class=asset_class,
                has_reliable_volume=vol_reliable,
                as_of=as_of,
                precomputed_ind=ind_vals if ind_vals else None,
                precomputed_structure=structure,
            )
        )
        needs_liq_pa = strategy_ids is None or bool(
            strategy_ids & {"sr_reaction", "liquidity_sweep_reversal"}
        )
        liq_sr = (
            precomputed_liq_sr
            if precomputed_liq_sr is not None
            else (
                self._liquidity_analyzer.analyze(
                    symbol, timeframe, bars, asset_class=asset_class, as_of=as_of
                )
                if needs_liq_pa
                else None
            )
        )
        pa_report = (
            precomputed_pa
            if precomputed_pa is not None
            else (
                self._pa_analyzer.analyze(
                    symbol, timeframe, bars, asset_class=asset_class, as_of=as_of
                )
                if strategy_ids is None
                else None
            )
        )

        evaluations: list[StrategySetupEvaluation] = []
        for entry in self._registry.values():
            if strategy_ids is not None and entry.strategy_id not in strategy_ids:
                continue
            ev = self._evaluate_single(
                entry=entry,
                symbol=symbol,
                asset_class=asset_class,
                timeframe=timeframe,
                bars=bars,
                regime=regime,
                ind_vals=ind_vals,
                structure=structure,
                liq_sr=liq_sr,
                pa_report=pa_report,
                policy=policy,
                reference_price=reference_price,
                htf_bias=htf_bias,
                event_blackout_active=event_blackout_active,
                low_liquidity=low_liquidity,
                vol_reliable=vol_reliable,
            )
            evaluations.append(ev)

        # Deduplicate correlated strategies within same correlation_group + direction
        candidates = [
            e
            for e in evaluations
            if e.eligible and e.direction in {TradeDecision.LONG, TradeDecision.SHORT}
        ]
        best_by_group: dict[tuple[str, TradeDecision], StrategySetupEvaluation] = {}
        deduped_ids: list[str] = []

        for cand in sorted(candidates, key=lambda x: x.confidence, reverse=True):
            key = (cand.correlation_group, cand.direction)
            if key not in best_by_group:
                best_by_group[key] = cand
            else:
                cand.correlated_duplicate_of = best_by_group[key].strategy_id
                deduped_ids.append(cand.strategy_id)

        independent = list(best_by_group.values())
        long_ind = [e for e in independent if e.direction == TradeDecision.LONG]
        short_ind = [e for e in independent if e.direction == TradeDecision.SHORT]

        reasons: list[str] = []
        conflict_detected = bool(long_ind and short_ind)

        if conflict_detected:
            long_names = ", ".join(e.strategy_id for e in long_ind)
            short_names = ", ".join(e.strategy_id for e in short_ind)
            reasons.append(
                f"Unresolved strategy conflict: LONG ({long_names}) vs SHORT ({short_names}). "
                "Defaulting to NO_TRADE."
            )
            return AdvancedStrategyReport(
                symbol=symbol,
                asset_class=asset_class,
                timeframe=timeframe,
                regime=regime,
                final_decision=TradeDecision.NO_TRADE,
                confidence=0.0,
                independent_supporting_strategies=[],
                correlated_strategies_deduplicated=deduped_ids,
                conflict_detected=True,
                decision_reasons=reasons,
                evaluations=evaluations,
            )

        if not independent:
            reasons.append(
                f"No eligible strategy passed setup and risk validation in regime "
                f"'{regime.primary_regime.value}'."
            )
            return AdvancedStrategyReport(
                symbol=symbol,
                asset_class=asset_class,
                timeframe=timeframe,
                regime=regime,
                final_decision=TradeDecision.NO_TRADE,
                confidence=0.0,
                correlated_strategies_deduplicated=deduped_ids,
                conflict_detected=False,
                decision_reasons=reasons,
                evaluations=evaluations,
            )

        winner = max(independent, key=lambda x: x.confidence)
        winner.selected = True
        supporting_ids = [e.strategy_id for e in independent]
        reasons.append(
            f"Selected '{winner.strategy_id}' ({winner.direction.value}) with "
            f"{len(supporting_ids)} independent strategy group(s) aligned."
        )
        if deduped_ids:
            reasons.append(f"Deduplicated correlated strategies: {', '.join(deduped_ids)}.")

        return AdvancedStrategyReport(
            symbol=symbol,
            asset_class=asset_class,
            timeframe=timeframe,
            regime=regime,
            selected_strategy_id=winner.strategy_id,
            selected_strategy_version=winner.version,
            final_decision=winner.direction,
            confidence=winner.confidence,
            entry_price=winner.entry_price,
            stop_loss=winner.stop_loss,
            take_profit=winner.take_profit,
            risk_reward_ratio=winner.risk_reward_ratio,
            independent_supporting_strategies=supporting_ids,
            correlated_strategies_deduplicated=deduped_ids,
            conflict_detected=False,
            decision_reasons=reasons,
            evaluations=evaluations,
        )

    def _evaluate_single(
        self,
        *,
        entry: StrategyRegistryEntry,
        symbol: str,
        asset_class: AssetClass,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        regime: MarketRegimeAssessment,
        ind_vals: Mapping[str, float | None],
        structure: AdvancedMarketStructureReport,
        liq_sr: LiquiditySRReport | None,
        pa_report: AdvancedPriceActionReport | None,
        policy: RiskPolicy,
        reference_price: float | None,
        htf_bias: SignalDirection | None,
        event_blackout_active: bool,
        low_liquidity: bool,
        vol_reliable: bool,
    ) -> StrategySetupEvaluation:
        rejections: list[str] = []
        missing: list[str] = []
        invalidations: list[str] = []

        profile = MARKET_PROFILES[asset_class]
        if asset_class not in entry.supported_markets:
            rejections.append(f"Market '{asset_class.value}' is not supported by {entry.name}.")
        if (
            timeframe not in profile.supported_timeframes
            or timeframe not in entry.supported_timeframes
        ):
            rejections.append(
                f"Timeframe '{timeframe.value}' is not supported for "
                f"{asset_class.value} / {entry.name}."
            )
        if entry.requires_reliable_volume and not vol_reliable:
            missing.append("reliable_volume")
            rejections.append("Strategy requires reliable volume data.")
        if len(bars) < entry.min_bars:
            missing.append(f"min_bars({entry.min_bars})")
            rejections.append(f"Insufficient bars: {len(bars)} < {entry.min_bars}.")

        for req_ind in entry.required_indicators:
            if ind_vals.get(req_ind) is None:
                missing.append(req_ind)

        if missing and "reliable_volume" not in missing:
            rejections.append(f"Missing required indicators/data: {', '.join(missing)}.")

        if event_blackout_active:
            invalidations.append("Event blackout active.")
            rejections.append("Event blackout active.")
        if low_liquidity:
            invalidations.append("Low liquidity condition active.")
            rejections.append("Low liquidity condition active.")
        if regime.primary_regime == DetailedMarketRegime.UNCERTAIN_OR_UNSTABLE:
            invalidations.append("Market regime is uncertain or unstable.")
            rejections.append("Market regime is uncertain or unstable.")

        natr = regime.features.normalized_atr_pct
        if natr is not None and natr > policy.volatility_high_atr_pct * 1.5:
            invalidations.append(f"Extreme volatility ({natr:.2f}% NATR).")
            rejections.append(
                f"Volatility {natr:.2f}% exceeds maximum safe threshold "
                f"({policy.volatility_high_atr_pct * 1.5:.2f}%)."
            )

        suitable = regime.primary_regime in entry.suitable_regimes or any(
            sec in entry.suitable_regimes for sec in regime.secondary_regimes
        )
        if not suitable:
            rejections.append(
                f"Regime '{regime.primary_regime.value}' is unsuitable for '{entry.name}'."
            )

        if rejections:
            return StrategySetupEvaluation(
                strategy_id=entry.strategy_id,
                version=entry.version,
                correlation_group=entry.correlation_group,
                eligible=False,
                selected=False,
                invalidating_conditions=invalidations,
                missing_inputs=missing,
                rejection_reasons=rejections,
            )

        # Compute setup candidate
        close = bars[-1].close
        atr = ind_vals.get("atr_14") or 0.0
        ema_20 = ind_vals.get("ema_12")
        ema_50 = ind_vals.get("ema_26")
        rsi = ind_vals.get("rsi_14")
        adx = ind_vals.get("adx_14")
        macd_hist = ind_vals.get("macd_hist")
        bb_upper = ind_vals.get("bb_upper")
        bb_lower = ind_vals.get("bb_lower")
        bb_middle = ind_vals.get("bb_middle")

        direction = TradeDecision.NO_TRADE
        stop_loss: float | None = None
        take_profit: float | None = None
        stop_logic = ""
        target_logic = ""
        met: list[str] = []
        evidence: list[str] = []
        conf = 0.0

        sid = entry.strategy_id
        if sid == "trend_following" and ema_20 is not None and ema_50 is not None and atr > 0:
            if (
                regime.primary_regime == DetailedMarketRegime.TRENDING_BULLISH
                and close > ema_20 > ema_50
                and (rsi is None or 45.0 <= rsi <= 72.0)
            ):
                direction = TradeDecision.LONG
                stop_loss = close - 1.5 * atr
                take_profit = close + 3.0 * atr
                stop_logic = "1.5x ATR(14) below entry"
                target_logic = "3.0x ATR(14) trend target (2.0 R:R)"
                met.extend(["Bullish EMA(20)>EMA(50) alignment", "Trending bullish regime"])
                conf = 0.76
            elif (
                regime.primary_regime == DetailedMarketRegime.TRENDING_BEARISH
                and close < ema_20 < ema_50
                and (rsi is None or 28.0 <= rsi <= 55.0)
            ):
                direction = TradeDecision.SHORT
                stop_loss = close + 1.5 * atr
                take_profit = close - 3.0 * atr
                stop_logic = "1.5x ATR(14) above entry"
                target_logic = "3.0x ATR(14) trend target (2.0 R:R)"
                met.extend(["Bearish EMA(20)<EMA(50) alignment", "Trending bearish regime"])
                conf = 0.76
        elif sid == "pullback_trading" and ema_20 is not None and ema_50 is not None and atr > 0:
            dist_ema20 = abs(close - ema_20)
            if (
                regime.primary_regime == DetailedMarketRegime.TRENDING_BULLISH
                and ema_20 > ema_50
                and dist_ema20 <= 1.0 * atr
                and close >= ema_50
            ):
                direction = TradeDecision.LONG
                stop_loss = min(ema_50, close - 1.2 * atr)
                take_profit = close + 2.5 * atr
                stop_logic = "Below EMA(50) or 1.2x ATR(14)"
                target_logic = "2.5x ATR(14) swing continuation"
                met.extend(["Pullback into EMA(20) value zone", "Bullish trend intact"])
                conf = 0.74
            elif (
                regime.primary_regime == DetailedMarketRegime.TRENDING_BEARISH
                and ema_20 < ema_50
                and dist_ema20 <= 1.0 * atr
                and close <= ema_50
            ):
                direction = TradeDecision.SHORT
                stop_loss = max(ema_50, close + 1.2 * atr)
                take_profit = close - 2.5 * atr
                stop_logic = "Above EMA(50) or 1.2x ATR(14)"
                target_logic = "2.5x ATR(14) swing continuation"
                met.extend(["Pullback into EMA(20) value zone", "Bearish trend intact"])
                conf = 0.74
        elif (
            sid == "momentum_continuation" and macd_hist is not None and rsi is not None and atr > 0
        ):
            if (
                regime.primary_regime
                in {
                    DetailedMarketRegime.TRENDING_BULLISH,
                    DetailedMarketRegime.BREAKOUT_CONDITIONS,
                }
                and macd_hist > 0
                and 52.0 <= rsi <= 72.0
                and ema_20 is not None
                and close > ema_20
            ):
                direction = TradeDecision.LONG
                stop_loss = close - 1.5 * atr
                take_profit = close + 3.0 * atr
                stop_logic = "1.5x ATR(14) below entry"
                target_logic = "3.0x ATR(14) momentum target"
                met.extend(["Positive MACD histogram", "RSI momentum zone (52-72)"])
                conf = 0.73
            elif (
                regime.primary_regime
                in {
                    DetailedMarketRegime.TRENDING_BEARISH,
                    DetailedMarketRegime.BREAKOUT_CONDITIONS,
                }
                and macd_hist < 0
                and 28.0 <= rsi <= 48.0
                and ema_20 is not None
                and close < ema_20
            ):
                direction = TradeDecision.SHORT
                stop_loss = close + 1.5 * atr
                take_profit = close - 3.0 * atr
                stop_logic = "1.5x ATR(14) above entry"
                target_logic = "3.0x ATR(14) momentum target"
                met.extend(["Negative MACD histogram", "RSI bearish momentum zone (28-48)"])
                conf = 0.73
        elif sid == "range_trading" and rsi is not None and bb_upper and bb_lower and atr > 0:
            if adx is not None and adx < 24.0:
                if close <= bb_lower + 0.35 * atr and rsi <= 38.0:
                    direction = TradeDecision.LONG
                    stop_loss = close - 1.0 * atr
                    take_profit = close + 2.0 * atr
                    stop_logic = "1.0x ATR(14) outside lower range"
                    target_logic = "2.0x ATR(14) opposite range move"
                    met.extend(["Low ADX sideways condition", "Price at lower range + RSI <= 38"])
                    conf = 0.70
                elif close >= bb_upper - 0.35 * atr and rsi >= 62.0:
                    direction = TradeDecision.SHORT
                    stop_loss = close + 1.0 * atr
                    take_profit = close - 2.0 * atr
                    stop_logic = "1.0x ATR(14) outside upper range"
                    target_logic = "2.0x ATR(14) opposite range move"
                    met.extend(["Low ADX sideways condition", "Price at upper range + RSI >= 62"])
                    conf = 0.70
        elif (
            sid == "mean_reversion"
            and bb_upper
            and bb_lower
            and bb_middle
            and rsi is not None
            and atr > 0
        ):
            if close < bb_lower and rsi < 35.0 and (bb_middle - close) >= 1.5 * atr:
                direction = TradeDecision.LONG
                stop_loss = close - 1.25 * atr
                take_profit = bb_middle
                stop_logic = "1.25x ATR(14) beyond lower extreme"
                target_logic = "Mean reversion to 20-period Bollinger middle band"
                met.extend(["Price stretched below lower BB", "RSI < 35 oversold extreme"])
                conf = 0.71
            elif close > bb_upper and rsi > 65.0 and (close - bb_middle) >= 1.5 * atr:
                direction = TradeDecision.SHORT
                stop_loss = close + 1.25 * atr
                take_profit = bb_middle
                stop_logic = "1.25x ATR(14) beyond upper extreme"
                target_logic = "Mean reversion to 20-period Bollinger middle band"
                met.extend(["Price stretched above upper BB", "RSI > 65 overbought extreme"])
                conf = 0.71
        elif sid == "volatility_breakout" and bb_upper and bb_lower and atr > 0:
            if close > bb_upper and bars[-1].close > bars[-1].open:
                direction = TradeDecision.LONG
                stop_loss = close - 1.5 * atr
                take_profit = close + 3.0 * atr
                stop_logic = "1.5x ATR(14) below breakout close"
                target_logic = "3.0x ATR(14) volatility expansion target"
                met.extend(["Bullish close above upper Bollinger Band", "Volatility expansion"])
                conf = 0.75
            elif close < bb_lower and bars[-1].close < bars[-1].open:
                direction = TradeDecision.SHORT
                stop_loss = close + 1.5 * atr
                take_profit = close - 3.0 * atr
                stop_logic = "1.5x ATR(14) above breakout close"
                target_logic = "3.0x ATR(14) volatility expansion target"
                met.extend(["Bearish close below lower Bollinger Band", "Volatility expansion"])
                conf = 0.75
        elif sid == "sr_reaction" and atr > 0 and liq_sr is not None:
            zones = list(liq_sr.support_zones) + list(liq_sr.resistance_zones)
            for z in zones:
                if z.reactions_count >= 2 and z.lower_bound <= close <= z.upper_bound:
                    if z.zone_type == "support" and bars[-1].close > bars[-1].open:
                        direction = TradeDecision.LONG
                        stop_loss = z.lower_bound - 0.75 * atr
                        take_profit = close + 2.0 * max(atr, close - stop_loss)
                        stop_logic = "0.75x ATR(14) below support zone"
                        target_logic = "2.0x risk target from support reaction"
                        met.append(
                            f"Bullish reaction inside {z.reactions_count}-touch support zone"
                        )
                        conf = 0.72
                        break
                    if z.zone_type == "resistance" and bars[-1].close < bars[-1].open:
                        direction = TradeDecision.SHORT
                        stop_loss = z.upper_bound + 0.75 * atr
                        take_profit = close - 2.0 * max(atr, stop_loss - close)
                        stop_logic = "0.75x ATR(14) above resistance zone"
                        target_logic = "2.0x risk target from resistance reaction"
                        met.append(
                            f"Bearish reaction inside {z.reactions_count}-touch resistance zone"
                        )
                        conf = 0.72
                        break
        elif sid == "liquidity_sweep_reversal" and atr > 0 and liq_sr is not None:
            recent_sweeps = [
                s for s in liq_sr.sweep_events if s.reclaimed_level and s.reversal_confirmed
            ]
            if recent_sweeps:
                latest_sweep = recent_sweeps[-1]
                if latest_sweep.kind == "sell_side_sweep":
                    direction = TradeDecision.LONG
                    stop_loss = latest_sweep.price_level - 0.75 * atr
                    take_profit = close + 2.0 * max(atr, close - stop_loss)
                    stop_logic = "0.75x ATR(14) below swept sell-side liquidity level"
                    target_logic = "2.0x risk target on reclaimed sweep"
                    met.append("Reclaimed sell-side liquidity sweep with reversal confirmation")
                    conf = 0.74
                elif latest_sweep.kind == "buy_side_sweep":
                    direction = TradeDecision.SHORT
                    stop_loss = latest_sweep.price_level + 0.75 * atr
                    take_profit = close - 2.0 * max(atr, stop_loss - close)
                    stop_logic = "0.75x ATR(14) above swept buy-side liquidity level"
                    target_logic = "2.0x risk target on reclaimed sweep"
                    met.append("Reclaimed buy-side liquidity sweep with reversal confirmation")
                    conf = 0.74

        if direction == TradeDecision.NO_TRADE or stop_loss is None or take_profit is None:
            return StrategySetupEvaluation(
                strategy_id=entry.strategy_id,
                version=entry.version,
                correlation_group=entry.correlation_group,
                eligible=False,
                selected=False,
                rejection_reasons=["Entry conditions not satisfied."],
            )

        # HTF alignment check
        if (
            htf_bias is not None
            and htf_bias != SignalDirection.NEUTRAL
            and (
                (direction == TradeDecision.LONG and htf_bias == SignalDirection.SHORT)
                or (direction == TradeDecision.SHORT and htf_bias == SignalDirection.LONG)
            )
        ):
            rejections.append("Setup conflicts with higher-timeframe directional bias.")

        # Risk-aware setup validation
        stop_dist = abs(close - stop_loss)
        reward_dist = abs(take_profit - close)
        if stop_dist <= 0:
            rejections.append("Invalid zero stop-loss distance.")
        else:
            if atr > 0 and stop_dist < 0.25 * atr:
                rejections.append("Stop distance is unreasonably tight (< 0.25x ATR).")
            if atr > 0 and stop_dist > 4.0 * atr:
                rejections.append("Stop distance is excessively wide (> 4.0x ATR).")
            rr = reward_dist / stop_dist
            if rr < policy.min_risk_reward_ratio:
                rejections.append(
                    f"Risk/reward {rr:.2f} is below policy minimum "
                    f"{policy.min_risk_reward_ratio:.2f}."
                )
        if reference_price is not None and reference_price > 0:
            drift_pct = abs(close - reference_price) / reference_price * 100.0
            if drift_pct > 1.5:
                rejections.append(
                    f"Entry drift {drift_pct:.2f}% from reference price exceeds 1.50%."
                )

        if rejections:
            return StrategySetupEvaluation(
                strategy_id=entry.strategy_id,
                version=entry.version,
                correlation_group=entry.correlation_group,
                eligible=False,
                selected=False,
                direction=TradeDecision.NO_TRADE,
                entry_price=round(close, 6),
                stop_loss=round(stop_loss, 6),
                take_profit=round(take_profit, 6),
                stop_loss_logic=stop_logic,
                target_logic=target_logic,
                entry_conditions_met=met,
                rejection_reasons=rejections,
            )

        rr_final = round(abs(take_profit - close) / abs(close - stop_loss), 3)
        evidence.extend(met)
        if pa_report is not None and pa_report.patterns:
            evidence.append(f"Price action patterns observed: {len(pa_report.patterns)}")
        if structure.bos_events:
            evidence.append(f"BOS events observed: {len(structure.bos_events)}")

        return StrategySetupEvaluation(
            strategy_id=entry.strategy_id,
            version=entry.version,
            correlation_group=entry.correlation_group,
            eligible=True,
            selected=False,
            direction=direction,
            confidence=round(conf, 3),
            entry_price=round(close, 6),
            stop_loss=round(stop_loss, 6),
            take_profit=round(take_profit, 6),
            risk_reward_ratio=rr_final,
            stop_loss_logic=stop_logic,
            target_logic=target_logic,
            entry_conditions_met=met,
            evidence=evidence,
        )
