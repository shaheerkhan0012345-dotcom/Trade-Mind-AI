"""Signal quality evaluation, generation, and Markdown report rendering."""

from __future__ import annotations

import uuid
from datetime import UTC, timedelta

from trademind.core.models import (
    MarketAnalysis,
    MarketRegime,
    OHLCVBar,
    SignalDirection,
    TradeSignal,
)
from trademind.intelligence.indicators import atr
from trademind.intelligence.news.schemas import ProcessedNewsItem
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    InstrumentSpec,
    PortfolioState,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import (
    DecisionReport,
    TradeDecision,
    TradingStyle,
)

_EXPIRY_HOURS_BY_STYLE: dict[TradingStyle, int] = {
    TradingStyle.SCALPING: 2,
    TradingStyle.INTRADAY: 8,
    TradingStyle.SWING: 72,
    TradingStyle.POSITION: 168,
}


def _evaluate_confidence(
    report: DecisionReport,
    *,
    rr: float | None,
    min_rr: float,
    news_items: list[ProcessedNewsItem] | None,
) -> ConfidenceAssessment:
    factors: dict[str, float] = {}
    factors["strategy_fit"] = (
        report.strategy_evaluations[0].fit_score if report.strategy_evaluations else 0.0
    )
    factors["risk_reward"] = 1.0 if (rr is not None and rr >= min_rr) else 0.0
    factors["data_quality"] = 1.0 if not report.no_trade_conditions else 0.2
    factors["evidence_balance"] = (
        1.0
        if report.evidence and not report.contradictory_evidence
        else (0.6 if report.evidence else 0.0)
    )
    factors["news_alignment"] = 0.8 if news_items else 0.5

    if report.decision == TradeDecision.NO_TRADE:
        return ConfidenceAssessment(
            score=0.0,
            tier=ConfidenceTier.NONE,
            quality_factors=factors,
        )

    score = round(sum(factors.values()) / len(factors), 4)
    if score >= 0.78:
        tier = ConfidenceTier.HIGH
    elif score >= 0.55:
        tier = ConfidenceTier.MODERATE
    else:
        tier = ConfidenceTier.LOW

    return ConfidenceAssessment(
        score=score,
        tier=tier,
        quality_factors=factors,
    )


def render_signal_markdown(signal: StructuredTradeSignal) -> str:
    """Render a StructuredTradeSignal as a standardized Markdown report."""
    lines = [
        f"# TradeMind AI Signal — {signal.asset} ({signal.direction.value})",
        "",
        f"- **Signal ID**: `{signal.signal_id}`",
        f"- **Market / Provider**: {signal.market_type.value} | {signal.exchange_or_provider}",
        f"- **Style / Timeframe**: {signal.trading_style.value} | {signal.timeframe.value}",
        f"- **Data Timestamp**: {signal.data_timestamp.isoformat()}",
        f"- **Signal Expiry**: {signal.signal_expiry.isoformat()}",
        f"- **Strategy**: {signal.strategy_name or 'N/A'}",
        "",
        "## Execution & Risk Parameters",
        f"- **Entry Price**: {signal.entry_price if signal.entry_price is not None else 'N/A'}",
        f"- **Stop-Loss**: {signal.stop_loss if signal.stop_loss is not None else 'N/A'}",
        f"- **Take-Profit 1 / 2 / 3**: "
        f"{signal.take_profit_1} / {signal.take_profit_2} / {signal.take_profit_3}",
        f"- **Risk/Reward**: {signal.risk_reward if signal.risk_reward is not None else 'N/A'}",
        f"- **Position Size**: {signal.position_size} {signal.size_unit}",
        f"- **Risk Amount**: ${signal.risk_amount:,.2f}",
        "",
        "## Evidence & Conditions",
        f"- **Market Conditions**: {signal.market_conditions}",
        f"- **Confidence**: {signal.confidence_assessment.score:.2f} "
        f"({signal.confidence_assessment.tier.value}) — "
        f"{signal.confidence_assessment.calibration_note}",
    ]
    if signal.supporting_technical_evidence:
        lines.append("- **Technical Evidence**: " + "; ".join(signal.supporting_technical_evidence))
    if signal.supporting_news_evidence:
        lines.append("- **News Evidence**: " + "; ".join(signal.supporting_news_evidence))
    if signal.invalidation_conditions:
        lines.append("- **Invalidation**: " + "; ".join(signal.invalidation_conditions))
    if signal.data_limitations:
        lines.append("- **Data Limitations**: " + "; ".join(signal.data_limitations))
    if signal.risk_warnings:
        lines.append("- **Risk Warnings**: " + "; ".join(signal.risk_warnings))
    return "\n".join(lines)


class TradeSignalGenerator:
    """Generates risk-governed LONG, SHORT, or NO_TRADE signals."""

    def __init__(self, risk_engine: RiskManagementEngine | None = None) -> None:
        self._risk = risk_engine or RiskManagementEngine()

    def generate_from_decision(
        self,
        decision_report: DecisionReport,
        *,
        spec: InstrumentSpec,
        portfolio: PortfolioState,
        exchange_or_provider: str = "unspecified",
        news_items: list[ProcessedNewsItem] | None = None,
        atr_value: float | None = None,
        correlated_symbols: list[str] | None = None,
    ) -> StructuredTradeSignal:
        """Convert a 18-step DecisionReport into a 22-field StructuredTradeSignal."""
        req = decision_report.request
        ts = (
            req.analysis_date.astimezone(UTC)
            if req.analysis_date.tzinfo
            else req.analysis_date.replace(tzinfo=UTC)
        )
        expiry = ts + timedelta(hours=_EXPIRY_HOURS_BY_STYLE[req.trading_style])
        signal_id = f"tm-{uuid.uuid4().hex[:12]}"
        news_ev = [f"{n.publisher}: {n.headline}" for n in (news_items or [])[:3]]
        market_cond = (
            f"Regime={decision_report.market_regime.value}; "
            f"Strategy={decision_report.preferred_strategy or 'none'}"
        )

        entry = decision_report.risk_assessment.suggested_entry
        stop = decision_report.risk_assessment.suggested_stop_loss
        rr = decision_report.risk_assessment.estimated_risk_reward

        if (
            decision_report.decision == TradeDecision.NO_TRADE
            or entry is None
            or stop is None
            or rr is None
            or rr < self._risk.policy.min_risk_reward_ratio
        ):
            reasons = list(decision_report.no_trade_conditions)
            if rr is not None and rr < self._risk.policy.min_risk_reward_ratio:
                reasons.append(
                    f"Risk/reward ({rr}) below policy minimum "
                    f"({self._risk.policy.min_risk_reward_ratio})."
                )
            return StructuredTradeSignal(
                signal_id=signal_id,
                asset=req.symbol,
                exchange_or_provider=exchange_or_provider,
                market_type=req.market,
                direction=TradeDecision.NO_TRADE,
                trading_style=req.trading_style,
                timeframe=req.timeframe,
                data_timestamp=ts,
                market_conditions=market_cond,
                supporting_technical_evidence=decision_report.evidence,
                supporting_news_evidence=news_ev,
                invalidation_conditions=reasons or ["Requirements not met; remain flat."],
                signal_expiry=expiry,
                confidence_assessment=_evaluate_confidence(
                    decision_report,
                    rr=rr,
                    min_rr=self._risk.policy.min_risk_reward_ratio,
                    news_items=news_items,
                ),
                data_limitations=decision_report.missing_information,
                strategy_name=decision_report.preferred_strategy,
            )

        sizing = self._risk.calculate_position_size(
            direction=decision_report.decision,
            entry_price=entry,
            stop_loss=stop,
            spec=spec,
            portfolio=portfolio,
            regime=decision_report.market_regime,
            atr_value=atr_value,
            correlated_symbols=correlated_symbols,
        )
        if not sizing.approved:
            return StructuredTradeSignal(
                signal_id=signal_id,
                asset=req.symbol,
                exchange_or_provider=exchange_or_provider,
                market_type=req.market,
                direction=TradeDecision.NO_TRADE,
                trading_style=req.trading_style,
                timeframe=req.timeframe,
                data_timestamp=ts,
                market_conditions=market_cond,
                supporting_technical_evidence=decision_report.evidence,
                supporting_news_evidence=news_ev,
                invalidation_conditions=sizing.rejection_reasons,
                signal_expiry=expiry,
                confidence_assessment=ConfidenceAssessment(score=0.0, tier=ConfidenceTier.NONE),
                data_limitations=decision_report.missing_information,
                strategy_name=decision_report.preferred_strategy,
            )

        stop_dist = abs(entry - stop)
        sign = 1.0 if decision_report.decision == TradeDecision.LONG else -1.0
        tp1 = round(entry + sign * stop_dist * max(self._risk.policy.min_risk_reward_ratio, 1.5), 6)
        tp2 = round(entry + sign * stop_dist * 2.5, 6)
        tp3 = round(entry + sign * stop_dist * 3.5, 6)
        zone = (
            round(min(entry, entry - sign * 0.2 * stop_dist), 6),
            round(max(entry, entry - sign * 0.2 * stop_dist), 6),
        )

        conf = _evaluate_confidence(
            decision_report,
            rr=rr,
            min_rr=self._risk.policy.min_risk_reward_ratio,
            news_items=news_items,
        )

        return StructuredTradeSignal(
            signal_id=signal_id,
            asset=req.symbol,
            exchange_or_provider=exchange_or_provider,
            market_type=req.market,
            direction=decision_report.decision,
            trading_style=req.trading_style,
            timeframe=req.timeframe,
            data_timestamp=ts,
            entry_price=entry,
            entry_zone=zone,
            stop_loss=stop,
            take_profit_1=tp1,
            take_profit_2=tp2,
            take_profit_3=tp3,
            risk_reward=round(abs(tp1 - entry) / stop_dist, 2),
            position_size=sizing.position_size,
            size_unit=sizing.size_unit,
            risk_amount=sizing.risk_amount,
            supporting_technical_evidence=decision_report.evidence,
            supporting_news_evidence=news_ev,
            market_conditions=market_cond,
            invalidation_conditions=[
                f"Price closes beyond stop-loss {stop}",
                f"Market regime invalidates {decision_report.preferred_strategy}",
            ],
            signal_expiry=expiry,
            confidence_assessment=conf,
            data_limitations=decision_report.missing_information,
            strategy_name=decision_report.preferred_strategy,
            risk_warnings=sizing.warnings,
        )

    def generate(
        self,
        analysis: MarketAnalysis,
        bars: list[OHLCVBar],
        strategy_name: str,
    ) -> TradeSignal | None:
        """SignalGenerator Protocol implementation returning core TradeSignal or None."""
        if not bars or analysis.trend_bias == SignalDirection.NEUTRAL:
            return None
        if analysis.regime == MarketRegime.UNKNOWN:
            return None

        atr_vals = atr(bars, period=min(14, max(1, len(bars) - 1)))
        atr_val = (
            atr_vals[-1]
            if atr_vals and atr_vals[-1] is not None
            else (bars[-1].high - bars[-1].low)
        )
        if atr_val <= 0:
            return None

        entry = bars[-1].close
        stop_dist = atr_val * 1.5
        if analysis.trend_bias == SignalDirection.LONG:
            stop = round(entry - stop_dist, 6)
            tp = round(entry + stop_dist * max(self._risk.policy.min_risk_reward_ratio, 2.0), 6)
        else:
            stop = round(entry + stop_dist, 6)
            tp = round(entry - stop_dist * max(self._risk.policy.min_risk_reward_ratio, 2.0), 6)

        rr = round(abs(tp - entry) / stop_dist, 2)
        if rr < self._risk.policy.min_risk_reward_ratio:
            return None

        return TradeSignal(
            signal_id=f"tm-{uuid.uuid4().hex[:12]}",
            symbol=analysis.symbol,
            direction=analysis.trend_bias,
            timeframe=analysis.timeframe,
            strategy_name=strategy_name,
            entry_price=entry,
            stop_loss=stop,
            take_profit=tp,
            confidence=0.65,
            risk_reward_ratio=rr,
            generated_at=analysis.analyzed_at,
            invalidation_reason=f"Stop-loss at {stop}",
            rationale=f"Generated from {analysis.regime.value} via {strategy_name}",
        )
