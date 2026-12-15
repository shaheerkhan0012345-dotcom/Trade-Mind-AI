"""Phase 18.6: Unified Advanced Intelligence and Signal Integration Pipeline."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field

from trademind.core.exceptions import AnalysisError
from trademind.core.models import AssetClass, OHLCVBar, SignalDirection, Timeframe
from trademind.core.persistence import (
    CURRENT_SCHEMA_VERSION,
    atomic_write_text,
    migrate_versioned_dict,
    safe_read_json,
)
from trademind.intelligence.analysis.advanced_price_action import (
    AdvancedPriceActionAnalyzer,
    AdvancedPriceActionReport,
)
from trademind.intelligence.analysis.engine import TIMEFRAME_DURATIONS, prepare_closed_bars
from trademind.intelligence.analysis.liquidity_sr import (
    LiquiditySRAnalyzer,
    LiquiditySRReport,
)
from trademind.intelligence.analysis.market_structure import (
    AdvancedMarketStructureAnalyzer,
    AdvancedMarketStructureReport,
    TrendClassification,
)
from trademind.intelligence.analysis.multi_timeframe import (
    MultiTimeframeConfluenceEngine,
    MultiTimeframeConfluenceReport,
    TimeframeRole,
)
from trademind.intelligence.indicators.engine import IndicatorEngine
from trademind.intelligence.market_data.markets import MARKET_PROFILES
from trademind.intelligence.market_data.normalizer import DataQualityTier, MarketDataNormalizer
from trademind.intelligence.signals.schemas import RiskPolicy
from trademind.intelligence.strategy.regime_intelligence import (
    ADVANCED_STRATEGY_REGISTRY,
    AdvancedStrategyEngine,
    AdvancedStrategyReport,
    DetailedMarketRegime,
)
from trademind.intelligence.strategy.schemas import TradeDecision

PublicDirection = Literal["BUY", "SELL", "NO_TRADE"]


class ExplainableDecisionBreakdown(BaseModel):
    """Structured explanation separating raw evidence from derived conclusions."""

    evidence_supporting_buy: list[str] = Field(default_factory=list)
    evidence_supporting_sell: list[str] = Field(default_factory=list)
    evidence_against_preferred: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    risk_concerns: list[str] = Field(default_factory=list)
    no_trade_reasons: list[str] = Field(default_factory=list)


class ReproducibilitySnapshot(BaseModel):
    """Serializable snapshot enabling deterministic reproduction of an analysis."""

    snapshot_id: str
    signal_id: str
    analysis_timestamp: datetime
    symbol: str
    asset_class: AssetClass
    timeframe: Timeframe
    market_data_references: dict[str, Any] = Field(default_factory=dict)
    analysis_configuration: dict[str, Any] = Field(default_factory=dict)
    strategy_versions: dict[str, str] = Field(default_factory=dict)
    indicator_parameters: dict[str, Any] = Field(default_factory=dict)
    evidence_records: dict[str, Any] = Field(default_factory=dict)
    signal_output: dict[str, Any] = Field(default_factory=dict)
    bars: list[dict[str, Any]] = Field(default_factory=list)
    bars_by_role: dict[str, dict[str, Any]] = Field(default_factory=dict)


class ReproducibilityStore:
    """Atomic, versioned JSON persistence store for historical analysis snapshots."""

    def __init__(self, store_dir: str | Path = "data/reproducibility") -> None:
        self._dir = Path(store_dir)

    def save(self, snapshot: ReproducibilitySnapshot) -> Path:
        path = self._dir / f"{snapshot.signal_id}.json"
        payload = snapshot.model_dump(mode="json")
        payload["schema_version"] = CURRENT_SCHEMA_VERSION
        atomic_write_text(path, json.dumps(payload, indent=2))
        return path

    def load(self, signal_id: str) -> ReproducibilitySnapshot:
        path = self._dir / f"{signal_id}.json"
        raw = safe_read_json(path)
        migrated = migrate_versioned_dict(raw)
        return ReproducibilitySnapshot.model_validate(migrated)


class UnifiedSignalReport(BaseModel):
    """Complete Phase 18.6 signal output with full structural, MTF, and risk explanation."""

    signal_id: str
    instrument: str
    market: AssetClass
    timeframe: Timeframe
    direction: PublicDirection
    analysis_timestamp: datetime
    reference_market_price: float | None = None
    entry_zone: tuple[float, float] | None = None
    stop_loss: float | None = None
    take_profit_levels: list[float] = Field(default_factory=list)
    risk_reward_estimate: float | None = None
    market_regime: str
    trend_direction: str
    market_structure: str
    liquidity_findings: list[str] = Field(default_factory=list)
    price_action_evidence: list[str] = Field(default_factory=list)
    multi_timeframe_agreement: str
    selected_strategy: str | None = None
    confluence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    conflicting_evidence: list[str] = Field(default_factory=list)
    data_quality_warnings: list[str] = Field(default_factory=list)
    signal_invalidation_conditions: list[str] = Field(default_factory=list)
    signal_expiry: datetime
    stages_executed: list[str] = Field(default_factory=list)
    explanation: ExplainableDecisionBreakdown
    snapshot: ReproducibilitySnapshot | None = None


def _hash_bars(bars: list[OHLCVBar]) -> str:
    payload = "|".join(
        f"{b.timestamp.isoformat()},{b.open},{b.high},{b.low},{b.close},{b.volume}" for b in bars
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class UnifiedIntelligencePipeline:
    """Integrates all Phase 18 analytical engines into TradeMind's signal workflow."""

    DEFAULT_INDICATOR_PARAMS: ClassVar[dict[str, Any]] = {
        "ema_fast": 12,
        "ema_slow": 26,
        "sma_periods": [20, 50],
        "rsi_period": 14,
        "adx_period": 14,
        "atr_period": 14,
        "bb_period": 20,
        "bb_std": 2.0,
        "swing_sensitivity": 2,
    }

    def __init__(
        self,
        *,
        indicator_engine: IndicatorEngine | None = None,
        structure_analyzer: AdvancedMarketStructureAnalyzer | None = None,
        liquidity_analyzer: LiquiditySRAnalyzer | None = None,
        price_action_analyzer: AdvancedPriceActionAnalyzer | None = None,
        mtf_engine: MultiTimeframeConfluenceEngine | None = None,
        strategy_engine: AdvancedStrategyEngine | None = None,
        normalizer: MarketDataNormalizer | None = None,
        reproducibility_store: ReproducibilityStore | None = None,
    ) -> None:
        self._indicators = indicator_engine or IndicatorEngine()
        self._structure = structure_analyzer or AdvancedMarketStructureAnalyzer(self._indicators)
        self._liquidity = liquidity_analyzer or LiquiditySRAnalyzer()
        self._pa = price_action_analyzer or AdvancedPriceActionAnalyzer(
            indicator_engine=self._indicators,
            structure_analyzer=self._structure,
            liquidity_analyzer=self._liquidity,
        )
        self._mtf = mtf_engine or MultiTimeframeConfluenceEngine(
            indicator_engine=self._indicators,
            structure_analyzer=self._structure,
            liquidity_analyzer=self._liquidity,
            price_action_analyzer=self._pa,
        )
        self._strategy = strategy_engine or AdvancedStrategyEngine()
        self._normalizer = normalizer or MarketDataNormalizer()
        self._store = reproducibility_store

    def run(
        self,
        symbol: str,
        asset_class: AssetClass,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        *,
        bars_by_role: dict[TimeframeRole, tuple[Timeframe, list[OHLCVBar]]] | None = None,
        provider: str = "unknown",
        risk_policy: RiskPolicy | None = None,
        min_confluence_score: float = 0.45,
        expiry_minutes: int = 240,
        event_blackout_active: bool = False,
        low_liquidity: bool = False,
        has_reliable_volume: bool | None = None,
        as_of: datetime | None = None,
        signal_id: str | None = None,
        persist_snapshot: bool = False,
    ) -> UnifiedSignalReport:
        """Execute applicable Phase 18.1-18.5 stages and emit a BUY, SELL, or NO_TRADE signal."""
        policy = risk_policy or RiskPolicy()
        ref_time = as_of.astimezone(UTC) if as_of else datetime.now(tz=UTC)
        sig_id = signal_id or f"SIG-{uuid.uuid4().hex[:10].upper()}"
        expiry_dt = ref_time + timedelta(minutes=expiry_minutes)
        stages: list[str] = []

        buy_evidence: list[str] = []
        sell_evidence: list[str] = []
        against_evidence: list[str] = []
        missing_evidence: list[str] = []
        risk_concerns: list[str] = []
        no_trade_reasons: list[str] = []
        dq_warnings: list[str] = []
        conflicts: list[str] = []
        invalidations: list[str] = []

        # Stage 1: Market & Timeframe Support + Data Validation
        stages.append("market_data_validation")
        profile = MARKET_PROFILES.get(asset_class)
        if profile is None or timeframe not in profile.supported_timeframes:
            reason = (
                f"Timeframe '{timeframe.value}' is not supported for market '{asset_class.value}'."
            )
            no_trade_reasons.append(reason)
            return self._build_no_trade_report(
                sig_id=sig_id,
                symbol=symbol,
                asset_class=asset_class,
                timeframe=timeframe,
                ref_time=ref_time,
                expiry_dt=expiry_dt,
                ref_price=bars[-1].close if bars else None,
                regime="unavailable",
                trend="unavailable",
                structure_desc="unavailable",
                mtf_desc="unavailable",
                stages=stages,
                buy_evidence=buy_evidence,
                sell_evidence=sell_evidence,
                against_evidence=against_evidence,
                missing_evidence=missing_evidence,
                risk_concerns=risk_concerns,
                no_trade_reasons=no_trade_reasons,
                dq_warnings=[reason],
                conflicts=conflicts,
                invalidations=invalidations,
                bars=bars,
                bars_by_role=bars_by_role,
                provider=provider,
                policy=policy,
                expiry_minutes=expiry_minutes,
                min_confluence_score=min_confluence_score,
                persist_snapshot=persist_snapshot,
            )

        if not bars:
            no_trade_reasons.append("No OHLCV candles supplied.")
            missing_evidence.append("ohlcv_candles")
            return self._build_no_trade_report(
                sig_id=sig_id,
                symbol=symbol,
                asset_class=asset_class,
                timeframe=timeframe,
                ref_time=ref_time,
                expiry_dt=expiry_dt,
                ref_price=None,
                regime="unavailable",
                trend="unavailable",
                structure_desc="unavailable",
                mtf_desc="unavailable",
                stages=stages,
                buy_evidence=buy_evidence,
                sell_evidence=sell_evidence,
                against_evidence=against_evidence,
                missing_evidence=missing_evidence,
                risk_concerns=risk_concerns,
                no_trade_reasons=no_trade_reasons,
                dq_warnings=["No market data provided."],
                conflicts=conflicts,
                invalidations=invalidations,
                bars=[],
                bars_by_role=bars_by_role,
                provider=provider,
                policy=policy,
                expiry_minutes=expiry_minutes,
                min_confluence_score=min_confluence_score,
                persist_snapshot=persist_snapshot,
            )

        norm = self._normalizer.normalize(
            bars, asset_class=asset_class, provider=provider, now=ref_time
        )
        dq_warnings.extend(norm.issues)

        if norm.quality_tier in (DataQualityTier.MISSING, DataQualityTier.INVALID):
            no_trade_reasons.append(
                f"Market data quality is '{norm.quality_tier.value}'; signal blocked."
            )
            missing_evidence.append("valid_ohlcv_candles")
            return self._build_no_trade_report(
                sig_id=sig_id,
                symbol=symbol,
                asset_class=asset_class,
                timeframe=timeframe,
                ref_time=ref_time,
                expiry_dt=expiry_dt,
                ref_price=bars[-1].close if bars else None,
                regime="unavailable",
                trend="unavailable",
                structure_desc="unavailable",
                mtf_desc="unavailable",
                stages=stages,
                buy_evidence=buy_evidence,
                sell_evidence=sell_evidence,
                against_evidence=against_evidence,
                missing_evidence=missing_evidence,
                risk_concerns=risk_concerns,
                no_trade_reasons=no_trade_reasons,
                dq_warnings=dq_warnings,
                conflicts=conflicts,
                invalidations=invalidations,
                bars=bars,
                bars_by_role=bars_by_role,
                provider=provider,
                policy=policy,
                expiry_minutes=expiry_minutes,
                min_confluence_score=min_confluence_score,
                persist_snapshot=persist_snapshot,
            )

        clean_bars = [c.to_ohlcv_bar() for c in norm.candles]
        try:
            closed_bars, _, prep_notes = prepare_closed_bars(clean_bars, timeframe, as_of=ref_time)
            dq_warnings.extend(prep_notes)
        except AnalysisError as exc:
            no_trade_reasons.append(str(exc))
            return self._build_no_trade_report(
                sig_id=sig_id,
                symbol=symbol,
                asset_class=asset_class,
                timeframe=timeframe,
                ref_time=ref_time,
                expiry_dt=expiry_dt,
                ref_price=clean_bars[-1].close if clean_bars else None,
                regime="unavailable",
                trend="unavailable",
                structure_desc="unavailable",
                mtf_desc="unavailable",
                stages=stages,
                buy_evidence=buy_evidence,
                sell_evidence=sell_evidence,
                against_evidence=against_evidence,
                missing_evidence=missing_evidence,
                risk_concerns=risk_concerns,
                no_trade_reasons=no_trade_reasons,
                dq_warnings=dq_warnings,
                conflicts=conflicts,
                invalidations=invalidations,
                bars=clean_bars,
                bars_by_role=bars_by_role,
                provider=provider,
                policy=policy,
                expiry_minutes=expiry_minutes,
                min_confluence_score=min_confluence_score,
                persist_snapshot=persist_snapshot,
            )

        ref_price = closed_bars[-1].close
        vol_reliable = (
            profile.volume_reliable_by_default
            if has_reliable_volume is None
            else has_reliable_volume
        )
        if not vol_reliable or all(b.volume <= 0 for b in closed_bars[-20:]):
            vol_reliable = False
            missing_evidence.append("reliable_volume")

        # Staleness check: normalizer STALE (for <=1h TFs) or bar age > 4x timeframe duration
        latest_ts = closed_bars[-1].timestamp
        is_intraday_short = timeframe in {
            Timeframe.M1,
            Timeframe.M5,
            Timeframe.M15,
            Timeframe.M30,
            Timeframe.H1,
        }
        if (is_intraday_short and norm.quality_tier == DataQualityTier.STALE) or (
            ref_time - latest_ts > TIMEFRAME_DURATIONS[timeframe] * 4
        ):
            no_trade_reasons.append("Market data is stale relative to analysis timestamp.")
            dq_warnings.append(
                f"Latest closed candle {latest_ts.isoformat()} is stale at {ref_time.isoformat()}."
            )

        # Stage 2: Market Regime Detection
        stages.append("market_regime_detection")
        regime_res = self._strategy._regime_detector.detect(
            symbol,
            timeframe,
            closed_bars,
            asset_class=asset_class,
            has_reliable_volume=vol_reliable,
            as_of=ref_time,
        )
        dq_warnings.extend(regime_res.warnings)

        # Stage 3-5: Trend, Market Structure, BOS & CHoCH
        stages.extend(["trend_analysis", "market_structure", "bos_and_choch"])
        struct_res: AdvancedMarketStructureReport = self._structure.analyze(
            symbol, timeframe, closed_bars, as_of=ref_time
        )
        dq_warnings.extend(struct_res.data_quality_warnings)

        if struct_res.current_trend in {
            TrendClassification.STRONG_BULLISH,
            TrendClassification.BULLISH,
            TrendClassification.WEAK_BULLISH,
        }:
            buy_evidence.append(f"Market structure trend: {struct_res.current_trend.value}")
        elif struct_res.current_trend in {
            TrendClassification.STRONG_BEARISH,
            TrendClassification.BEARISH,
            TrendClassification.WEAK_BEARISH,
        }:
            sell_evidence.append(f"Market structure trend: {struct_res.current_trend.value}")

        for bos in struct_res.bos_events[-3:]:
            msg = f"BOS {bos.direction.value} at {bos.broken_level:.4f}"
            if bos.direction == SignalDirection.LONG:
                buy_evidence.append(msg)
            elif bos.direction == SignalDirection.SHORT:
                sell_evidence.append(msg)

        for choch in struct_res.choch_events[-2:]:
            msg = f"CHoCH {choch.direction.value} at {choch.broken_level:.4f}"
            if choch.direction == SignalDirection.LONG:
                buy_evidence.append(msg)
            elif choch.direction == SignalDirection.SHORT:
                sell_evidence.append(msg)

        # Stage 6-7: Liquidity Analysis & Support/Resistance
        stages.extend(["liquidity_analysis", "support_and_resistance"])
        liq_res: LiquiditySRReport = self._liquidity.analyze(
            symbol, timeframe, closed_bars, asset_class=asset_class, as_of=ref_time
        )
        liquidity_findings: list[str] = []
        for lvl in liq_res.liquidity_levels[:4]:
            liquidity_findings.append(f"{lvl.kind}: {lvl.price:.4f}")
        for sw in liq_res.sweep_events[-3:]:
            desc = (
                f"{sw.kind} at {sw.price_level:.4f} "
                f"(reclaimed={sw.reclaimed_level}, reversal_confirmed={sw.reversal_confirmed})"
            )
            liquidity_findings.append(desc)
            if sw.reclaimed_level and sw.reversal_confirmed:
                if sw.kind == "sell_side_sweep":
                    buy_evidence.append(desc)
                else:
                    sell_evidence.append(desc)
        for z in (liq_res.support_zones + liq_res.resistance_zones)[:4]:
            liquidity_findings.append(
                f"{z.zone_type} zone [{z.lower_bound:.4f}, {z.upper_bound:.4f}] "
                f"(reactions={z.reactions_count})"
            )

        # Stage 8-9: Candlestick/Price Action & Fair Value Gaps
        stages.extend(["candlestick_and_price_action", "fair_value_gaps"])
        pa_res: AdvancedPriceActionReport = self._pa.analyze(
            symbol, timeframe, closed_bars, asset_class=asset_class, as_of=ref_time
        )
        pa_evidence: list[str] = []
        for pat in pa_res.patterns[-4:]:
            p_desc = f"{pat.pattern} ({pat.direction.value}, confirmed={pat.confirmed})"
            pa_evidence.append(p_desc)
            if pat.confirmed:
                if pat.direction == SignalDirection.LONG:
                    buy_evidence.append(p_desc)
                elif pat.direction == SignalDirection.SHORT:
                    sell_evidence.append(p_desc)
        for fvg in pa_res.fvgs[-3:]:
            fvg_status = (
                "invalidated"
                if fvg.invalidated
                else ("mitigated" if fvg.fully_mitigated else "open")
            )
            pa_evidence.append(
                f"{fvg.direction.value} FVG [{fvg.lower:.4f}, {fvg.upper:.4f}] ({fvg_status})"
            )

        # Stage 10 & 12: Multi-Timeframe Analysis & Confluence Scoring
        mtf_report: MultiTimeframeConfluenceReport | None = None
        htf_bias: SignalDirection | None = None
        if bars_by_role:
            stages.extend(["multi_timeframe_analysis", "confluence_scoring"])
            mtf_report = self._mtf.analyze(
                symbol,
                asset_class=asset_class,
                bars_by_role=bars_by_role,
                as_of=ref_time,
            )
            confluence_score = mtf_report.confluence_score
            conflicts.extend(mtf_report.conflicts)
            missing_evidence.extend(mtf_report.missing_data)
            mtf_agreement = (
                f"overall={mtf_report.overall_direction.value}, "
                f"agreements={len(mtf_report.agreements)}, "
                f"conflicts={len(mtf_report.conflicts)}"
            )
            if mtf_report.overall_direction != SignalDirection.NEUTRAL:
                htf_bias = mtf_report.overall_direction
            if mtf_report.conflicts:
                no_trade_reasons.append(
                    "Multi-timeframe conflict detected: " + "; ".join(mtf_report.conflicts)
                )
        else:
            stages.append("confluence_scoring")
            missing_evidence.append("multi_timeframe_bars")
            # Single-TF non-inflated confluence heuristic bounded by missing MTF
            base_conf = 0.45 * regime_res.features.trend_strength + 0.35 * regime_res.confidence
            if struct_res.bos_events:
                base_conf += 0.10
            if liq_res.support_zones or liq_res.resistance_zones:
                base_conf += 0.10
            confluence_score = round(min(0.85, base_conf), 4)
            mtf_agreement = "single_timeframe_only (no HTF/LTF alignment data)"

        # Stage 11: Strategy Evaluation (reuse already-computed structure/regime/liquidity/PA)
        stages.append("strategy_evaluation")
        strat_report: AdvancedStrategyReport = self._strategy.evaluate(
            symbol,
            asset_class,
            timeframe,
            closed_bars,
            risk_policy=policy,
            reference_price=ref_price,
            htf_bias=htf_bias,
            event_blackout_active=event_blackout_active,
            low_liquidity=low_liquidity,
            has_reliable_volume=vol_reliable,
            as_of=ref_time,
            precomputed_regime=regime_res,
            precomputed_structure=struct_res,
            precomputed_liq_sr=liq_res,
            precomputed_pa=pa_res,
        )
        if strat_report.conflict_detected:
            conflicts.extend(strat_report.decision_reasons)
            no_trade_reasons.extend(strat_report.decision_reasons)

        if regime_res.primary_regime == DetailedMarketRegime.UNCERTAIN_OR_UNSTABLE:
            no_trade_reasons.append("Market regime is uncertain or unstable.")

        if event_blackout_active:
            risk_concerns.append("Event blackout active.")
            no_trade_reasons.append("Event blackout active.")
        if low_liquidity:
            risk_concerns.append("Low liquidity condition active.")
            no_trade_reasons.append("Low liquidity condition active.")

        # Stage 13: Risk/Reward & Confluence Validation
        stages.append("risk_reward_validation")
        if confluence_score < min_confluence_score:
            no_trade_reasons.append(
                f"Confluence score {confluence_score:.2f} below threshold "
                f"{min_confluence_score:.2f}."
            )

        if strat_report.final_decision == TradeDecision.NO_TRADE:
            no_trade_reasons.extend(strat_report.decision_reasons)
        elif (
            strat_report.risk_reward_estimate
            if hasattr(strat_report, "risk_reward_estimate")
            else strat_report.risk_reward_ratio
        ) is None or (strat_report.risk_reward_ratio or 0.0) < policy.min_risk_reward_ratio:
            no_trade_reasons.append(
                f"Risk/reward below policy minimum {policy.min_risk_reward_ratio:.2f}."
            )

        if expiry_dt <= ref_time:
            no_trade_reasons.append("Signal setup is already expired.")

        # Stage 14: Signal Generation
        stages.append("signal_generation")
        direction: PublicDirection = "NO_TRADE"
        entry_zone: tuple[float, float] | None = None
        stop_loss: float | None = None
        tp_levels: list[float] = []
        rr_est: float | None = None
        selected_strategy: str | None = None

        if not no_trade_reasons and strat_report.final_decision in (
            TradeDecision.LONG,
            TradeDecision.SHORT,
        ):
            direction = "BUY" if strat_report.final_decision == TradeDecision.LONG else "SELL"
            selected_strategy = strat_report.selected_strategy_id
            ep = strat_report.entry_price
            sl = strat_report.stop_loss
            tp1 = strat_report.take_profit
            rr_est = strat_report.risk_reward_ratio
            if ep is not None and sl is not None and tp1 is not None:
                band = round(abs(ep - sl) * 0.1, 6)
                entry_zone = (round(ep - band, 6), round(ep + band, 6))
                stop_loss = sl
                risk_dist = abs(ep - sl)
                tp2 = (
                    round(ep + risk_dist * 2.5, 6)
                    if direction == "BUY"
                    else round(ep - risk_dist * 2.5, 6)
                )
                tp_levels = [tp1, tp2]
                invalidations.append(
                    f"Close beyond stop loss {stop_loss:.4f} invalidates {direction} setup."
                )
            else:
                direction = "NO_TRADE"
                no_trade_reasons.append("Incomplete entry/stop/target levels from strategy.")

        if direction == "BUY":
            against_evidence.extend(sell_evidence)
        elif direction == "SELL":
            against_evidence.extend(buy_evidence)
        if conflicts:
            against_evidence.extend(conflicts)

        explanation = ExplainableDecisionBreakdown(
            evidence_supporting_buy=buy_evidence,
            evidence_supporting_sell=sell_evidence,
            evidence_against_preferred=against_evidence,
            missing_evidence=missing_evidence,
            risk_concerns=risk_concerns,
            no_trade_reasons=no_trade_reasons if direction == "NO_TRADE" else [],
        )

        snapshot = self._build_snapshot(
            sig_id=sig_id,
            symbol=symbol,
            asset_class=asset_class,
            timeframe=timeframe,
            ref_time=ref_time,
            bars=closed_bars,
            bars_by_role=bars_by_role,
            provider=provider,
            policy=policy,
            expiry_minutes=expiry_minutes,
            min_confluence_score=min_confluence_score,
            evidence_records={
                "buy_evidence": buy_evidence,
                "sell_evidence": sell_evidence,
                "conflicts": conflicts,
                "liquidity_findings": liquidity_findings,
                "price_action_evidence": pa_evidence,
            },
            signal_output={
                "direction": direction,
                "selected_strategy": selected_strategy,
                "market_regime": regime_res.primary_regime.value,
                "confluence_score": confluence_score,
                "entry_zone": list(entry_zone) if entry_zone else None,
                "stop_loss": stop_loss,
                "take_profit_levels": tp_levels,
                "risk_reward_estimate": rr_est,
            },
        )
        if persist_snapshot and self._store is not None:
            self._store.save(snapshot)

        return UnifiedSignalReport(
            signal_id=sig_id,
            instrument=symbol,
            market=asset_class,
            timeframe=timeframe,
            direction=direction,
            analysis_timestamp=ref_time,
            reference_market_price=ref_price,
            entry_zone=entry_zone,
            stop_loss=stop_loss,
            take_profit_levels=tp_levels,
            risk_reward_estimate=rr_est,
            market_regime=regime_res.primary_regime.value,
            trend_direction=struct_res.current_trend.value,
            market_structure=struct_res.current_structure,
            liquidity_findings=liquidity_findings,
            price_action_evidence=pa_evidence,
            multi_timeframe_agreement=mtf_agreement,
            selected_strategy=selected_strategy,
            confluence_score=round(confluence_score, 4),
            conflicting_evidence=conflicts,
            data_quality_warnings=dq_warnings,
            signal_invalidation_conditions=invalidations,
            signal_expiry=expiry_dt,
            stages_executed=stages,
            explanation=explanation,
            snapshot=snapshot,
        )

    def reproduce_from_snapshot(self, snapshot: ReproducibilitySnapshot) -> UnifiedSignalReport:
        """Re-execute the pipeline deterministically from a persisted ReproducibilitySnapshot."""
        bars = [OHLCVBar.model_validate(b) for b in snapshot.bars]
        bars_by_role: dict[TimeframeRole, tuple[Timeframe, list[OHLCVBar]]] | None = None
        if snapshot.bars_by_role:
            bars_by_role = {}
            for role_str, payload in snapshot.bars_by_role.items():
                role = TimeframeRole(role_str)
                tf = Timeframe(payload["timeframe"])
                role_bars = [OHLCVBar.model_validate(b) for b in payload["bars"]]
                bars_by_role[role] = (tf, role_bars)

        cfg = snapshot.analysis_configuration
        policy = RiskPolicy.model_validate(cfg.get("risk_policy", {}))
        return self.run(
            snapshot.symbol,
            snapshot.asset_class,
            snapshot.timeframe,
            bars,
            bars_by_role=bars_by_role,
            provider=str(snapshot.market_data_references.get("provider", "unknown")),
            risk_policy=policy,
            min_confluence_score=float(cfg.get("min_confluence_score", 0.45)),
            expiry_minutes=int(cfg.get("expiry_minutes", 240)),
            as_of=snapshot.analysis_timestamp,
            signal_id=snapshot.signal_id,
            persist_snapshot=False,
        )

    def _build_snapshot(
        self,
        *,
        sig_id: str,
        symbol: str,
        asset_class: AssetClass,
        timeframe: Timeframe,
        ref_time: datetime,
        bars: list[OHLCVBar],
        bars_by_role: dict[TimeframeRole, tuple[Timeframe, list[OHLCVBar]]] | None,
        provider: str,
        policy: RiskPolicy,
        expiry_minutes: int,
        min_confluence_score: float,
        evidence_records: dict[str, Any],
        signal_output: dict[str, Any],
    ) -> ReproducibilitySnapshot:
        serialized_roles: dict[str, dict[str, Any]] = {}
        if bars_by_role:
            for role, (tf, r_bars) in bars_by_role.items():
                serialized_roles[role.value] = {
                    "timeframe": tf.value,
                    "bars": [b.model_dump(mode="json") for b in r_bars],
                }
        return ReproducibilitySnapshot(
            snapshot_id=f"SNAP-{sig_id}",
            signal_id=sig_id,
            analysis_timestamp=ref_time,
            symbol=symbol,
            asset_class=asset_class,
            timeframe=timeframe,
            market_data_references={
                "provider": provider,
                "bar_count": len(bars),
                "first_timestamp": bars[0].timestamp.isoformat() if bars else None,
                "last_timestamp": bars[-1].timestamp.isoformat() if bars else None,
                "ohlcv_sha256": _hash_bars(bars) if bars else None,
            },
            analysis_configuration={
                "risk_policy": policy.model_dump(mode="json"),
                "min_confluence_score": min_confluence_score,
                "expiry_minutes": expiry_minutes,
            },
            strategy_versions={k: v.version for k, v in ADVANCED_STRATEGY_REGISTRY.items()},
            indicator_parameters=dict(self.DEFAULT_INDICATOR_PARAMS),
            evidence_records=evidence_records,
            signal_output=signal_output,
            bars=[b.model_dump(mode="json") for b in bars],
            bars_by_role=serialized_roles,
        )

    def _build_no_trade_report(
        self,
        *,
        sig_id: str,
        symbol: str,
        asset_class: AssetClass,
        timeframe: Timeframe,
        ref_time: datetime,
        expiry_dt: datetime,
        ref_price: float | None,
        regime: str,
        trend: str,
        structure_desc: str,
        mtf_desc: str,
        stages: list[str],
        buy_evidence: list[str],
        sell_evidence: list[str],
        against_evidence: list[str],
        missing_evidence: list[str],
        risk_concerns: list[str],
        no_trade_reasons: list[str],
        dq_warnings: list[str],
        conflicts: list[str],
        invalidations: list[str],
        bars: list[OHLCVBar],
        bars_by_role: dict[TimeframeRole, tuple[Timeframe, list[OHLCVBar]]] | None,
        provider: str,
        policy: RiskPolicy,
        expiry_minutes: int,
        min_confluence_score: float,
        persist_snapshot: bool,
    ) -> UnifiedSignalReport:
        snapshot = self._build_snapshot(
            sig_id=sig_id,
            symbol=symbol,
            asset_class=asset_class,
            timeframe=timeframe,
            ref_time=ref_time,
            bars=bars,
            bars_by_role=bars_by_role,
            provider=provider,
            policy=policy,
            expiry_minutes=expiry_minutes,
            min_confluence_score=min_confluence_score,
            evidence_records={"no_trade_reasons": no_trade_reasons},
            signal_output={"direction": "NO_TRADE", "confluence_score": 0.0},
        )
        if persist_snapshot and self._store is not None:
            self._store.save(snapshot)
        return UnifiedSignalReport(
            signal_id=sig_id,
            instrument=symbol,
            market=asset_class,
            timeframe=timeframe,
            direction="NO_TRADE",
            analysis_timestamp=ref_time,
            reference_market_price=ref_price,
            entry_zone=None,
            stop_loss=None,
            take_profit_levels=[],
            risk_reward_estimate=None,
            market_regime=regime,
            trend_direction=trend,
            market_structure=structure_desc,
            multi_timeframe_agreement=mtf_desc,
            selected_strategy=None,
            confluence_score=0.0,
            conflicting_evidence=conflicts,
            data_quality_warnings=dq_warnings,
            signal_invalidation_conditions=invalidations,
            signal_expiry=expiry_dt,
            stages_executed=stages,
            explanation=ExplainableDecisionBreakdown(
                evidence_supporting_buy=buy_evidence,
                evidence_supporting_sell=sell_evidence,
                evidence_against_preferred=against_evidence,
                missing_evidence=missing_evidence,
                risk_concerns=risk_concerns,
                no_trade_reasons=no_trade_reasons,
            ),
            snapshot=snapshot,
        )
