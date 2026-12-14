"""Strategy evaluation engine validating regime, indicators, liquidity, and event risk."""

from __future__ import annotations

from trademind.core.logging import get_logger
from trademind.core.models import AssetClass, MarketAnalysis, MarketRegime, SignalDirection
from trademind.intelligence.analysis.schemas import TechnicalAnalysisReport
from trademind.intelligence.strategy.catalog import STRATEGY_CATALOG
from trademind.intelligence.strategy.schemas import (
    StrategyDefinition,
    StrategyEvaluationResult,
    TradeDecision,
)

logger = get_logger("intelligence.strategy.selector")


class StrategyEvaluationEngine:
    """Evaluates candidate strategies against observed market conditions."""

    def __init__(self, catalog: dict[str, StrategyDefinition] | None = None) -> None:
        self._catalog = catalog or STRATEGY_CATALOG

    def evaluate_all(
        self,
        report: TechnicalAnalysisReport,
        *,
        htf_bias: SignalDirection | None = None,
        event_blackout_active: bool = False,
        low_liquidity: bool = False,
        asset_class: AssetClass | None = None,
    ) -> list[StrategyEvaluationResult]:
        """Score every strategy in the catalog against actual evidence."""
        results: list[StrategyEvaluationResult] = []

        for name, strat in self._catalog.items():
            try:
                res = self._evaluate_single(
                    name,
                    strat,
                    report,
                    htf_bias=htf_bias,
                    event_blackout_active=event_blackout_active,
                    low_liquidity=low_liquidity,
                    asset_class=asset_class,
                )
            except Exception as exc:
                logger.exception("Strategy evaluation failed for %s: %s", name, exc)
                msg = f"Strategy evaluation exception: {exc}"
                res = StrategyEvaluationResult(
                    strategy=strat,
                    eligible=False,
                    fit_score=0.0,
                    direction=TradeDecision.NO_TRADE,
                    confidence=0.0,
                    matched_conditions=[],
                    failed_conditions=[msg],
                    rejection_reasons=[msg],
                    rejection_reason=msg,
                )
            results.append(res)

        return sorted(results, key=lambda r: (r.eligible, r.fit_score), reverse=True)

    def _evaluate_single(
        self,
        name: str,
        strat: StrategyDefinition,
        report: TechnicalAnalysisReport,
        *,
        htf_bias: SignalDirection | None = None,
        event_blackout_active: bool = False,
        low_liquidity: bool = False,
        asset_class: AssetClass | None = None,
    ) -> StrategyEvaluationResult:
        readings = report.indicator_readings
        adx_val = readings.get("adx_14")
        rsi_val = readings.get("rsi_14")
        st_dir = readings.get("supertrend_dir")
        pa = report.market_structure
        rel_vol = report.volume.relative_volume

        matched: list[str] = []
        failed: list[str] = []

        if asset_class is not None and asset_class not in strat.supported_markets:
            failed.append(f"Strategy '{name}' is not supported for '{asset_class.value}' market.")
        if strat.requires_reliable_volume and report.volume.average_volume <= 0:
            failed.append(f"Strategy '{name}' requires reliable volume, which is unavailable.")

        if event_blackout_active:
            failed.append("Tier-1 macroeconomic event blackout is active.")
        if low_liquidity:
            failed.append("Low liquidity / thin volume increases execution slippage risk.")

        if report.trend in strat.compatible_regimes:
            matched.append(f"Market regime '{report.trend.value}' matches strategy.")
        else:
            failed.append(f"Market regime '{report.trend.value}' is incompatible with {name}.")

        if name in ("trend_following", "pullback_trading", "momentum_continuation"):
            if (
                htf_bias is not None
                and htf_bias != SignalDirection.NEUTRAL
                and pa.direction_bias != SignalDirection.NEUTRAL
                and htf_bias != pa.direction_bias
            ):
                failed.append("Lower-timeframe bias contradicts higher-timeframe bias.")
            elif htf_bias is not None and htf_bias == pa.direction_bias:
                matched.append("HTF and LTF directional bias aligned.")

            if adx_val is not None:
                if adx_val >= 20.0:
                    matched.append(f"ADX(14)={adx_val:.1f} >= 20 confirms trend strength.")
                else:
                    failed.append(f"ADX(14)={adx_val:.1f} < 20 indicates weak trend.")

            if name == "trend_following" and st_dir is not None:
                expected_st = 1.0 if pa.direction_bias == SignalDirection.LONG else -1.0
                if pa.direction_bias != SignalDirection.NEUTRAL and st_dir == expected_st:
                    matched.append("Supertrend direction aligns with trend structure.")
                else:
                    failed.append("Supertrend does not confirm trend direction.")

            if name == "pullback_trading":
                if pa.retest_detected or (
                    report.smc.dealing_range is not None
                    and (
                        (
                            pa.direction_bias == SignalDirection.LONG
                            and report.smc.dealing_range.current_zone == "discount"
                        )
                        or (
                            pa.direction_bias == SignalDirection.SHORT
                            and report.smc.dealing_range.current_zone == "premium"
                        )
                    )
                ):
                    matched.append("Pullback/retest or discount-premium alignment detected.")
                else:
                    failed.append("No clear pullback retest or discount/premium zone entry.")

            if name == "momentum_continuation":
                if (pa.breakout_detected or pa.breakdown_detected) and rel_vol >= 1.1:
                    matched.append("Breakout/breakdown confirmed with >= 1.1x relative volume.")
                else:
                    failed.append("Missing volume-confirmed breakout/breakdown trigger.")

        elif name in ("range_trading", "mean_reversion"):
            if adx_val is not None and adx_val >= 25.0:
                failed.append(f"ADX(14)={adx_val:.1f} >= 25 indicates trending risk.")
            elif adx_val is not None:
                matched.append(f"ADX(14)={adx_val:.1f} < 25 supports non-trending setup.")

            if name == "range_trading":
                if pa.support_levels and pa.resistance_levels:
                    matched.append("Clear support and resistance bounds identified.")
                else:
                    failed.append("Missing clear range support/resistance boundaries.")

            if name == "mean_reversion" and rsi_val is not None:
                if rsi_val <= 35.0 or rsi_val >= 65.0:
                    matched.append(f"RSI(14)={rsi_val:.1f} shows mean-reversion stretch.")
                else:
                    failed.append(f"RSI(14)={rsi_val:.1f} is neutral (not stretched).")

        elif name == "volatility_breakout":
            if (pa.breakout_detected or pa.breakdown_detected) and report.volume.volume_spike:
                matched.append("Volatility breakout confirmed with volume spike.")
            else:
                failed.append("No volume-spike breakout from compression detected.")

        total_checks = len(matched) + len(failed)
        fit_score = round(len(matched) / total_checks, 4) if total_checks > 0 else 0.0
        eligible = len(failed) == 0 and len(matched) > 0
        rejection = "; ".join(failed) if failed else None

        strat_dir = TradeDecision.NO_TRADE
        if eligible:
            if pa.direction_bias == SignalDirection.LONG:
                strat_dir = TradeDecision.LONG
            elif pa.direction_bias == SignalDirection.SHORT:
                strat_dir = TradeDecision.SHORT

        atr_val = readings.get("atr_14")
        vwap_val = readings.get("vwap")
        entry_est = vwap_val if vwap_val is not None else None
        sl_est: float | None = None
        tp_est: float | None = None
        rr_est: float | None = None
        if (
            eligible
            and atr_val is not None
            and atr_val > 0
            and entry_est is not None
            and strat_dir != TradeDecision.NO_TRADE
        ):
            stop_dist = atr_val * 1.5
            sign = 1.0 if strat_dir == TradeDecision.LONG else -1.0
            sl_est = round(entry_est - sign * stop_dist, 6)
            tp_est = round(entry_est + sign * stop_dist * 2.0, 6)
            rr_est = 2.0

        return StrategyEvaluationResult(
            strategy=strat,
            eligible=eligible,
            fit_score=fit_score,
            direction=strat_dir,
            confidence=fit_score if eligible else 0.0,
            suggested_entry=entry_est,
            suggested_stop_loss=sl_est,
            suggested_take_profit=tp_est,
            risk_reward_ratio=rr_est,
            matched_conditions=matched,
            failed_conditions=failed,
            rejection_reasons=list(failed),
            rejection_reason=rejection,
        )

    def select_strategies(self, analysis: MarketAnalysis) -> list[str]:
        """StrategySelector Protocol implementation returning compatible strategy names."""
        compatible: list[str] = []
        for name, strat in self._catalog.items():
            if analysis.regime in strat.compatible_regimes:
                compatible.append(name)
        if not compatible and analysis.regime == MarketRegime.UNKNOWN:
            return []
        return compatible
