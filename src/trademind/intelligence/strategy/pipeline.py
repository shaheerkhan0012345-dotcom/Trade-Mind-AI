"""18-step Central AI Market Analysis & Strategy Selection Pipeline."""

from __future__ import annotations

from datetime import UTC, timedelta

from trademind.core.exceptions import AnalysisError
from trademind.core.models import (
    EconomicEvent,
    EventImpact,
    MarketRegime,
    OHLCVBar,
    SignalDirection,
    Timeframe,
)
from trademind.intelligence.analysis import (
    TechnicalAnalysisEngine,
    TechnicalAnalysisReport,
    prepare_closed_bars,
)
from trademind.intelligence.calendar import CalendarEventDetail, assess_event_impact
from trademind.intelligence.market_data.schemas import (
    EquityFundamentals,
    MarketQuote,
)
from trademind.intelligence.news import (
    NewsProcessor,
    ProcessedNewsItem,
    RawNewsArticle,
    SentimentLabel,
)
from trademind.intelligence.strategy.schemas import (
    AnalysisRequest,
    DecisionReport,
    ReasoningBreakdown,
    RiskCalculation,
    ScenarioAnalysis,
    TradeDecision,
)
from trademind.intelligence.strategy.selector import StrategyEvaluationEngine

_HTF_DEFAULT_MAP: dict[Timeframe, Timeframe] = {
    Timeframe.M1: Timeframe.M15,
    Timeframe.M5: Timeframe.H1,
    Timeframe.M15: Timeframe.H1,
    Timeframe.M30: Timeframe.H4,
    Timeframe.H1: Timeframe.H4,
    Timeframe.H4: Timeframe.D1,
    Timeframe.D1: Timeframe.W1,
    Timeframe.W1: Timeframe.W1,
}


class CentralIntelligenceEngine:
    """Executes the full 18-step disciplined research and decision pipeline."""

    def __init__(
        self,
        *,
        analysis_engine: TechnicalAnalysisEngine | None = None,
        strategy_engine: StrategyEvaluationEngine | None = None,
        news_processor: NewsProcessor | None = None,
    ) -> None:
        self._analysis = analysis_engine or TechnicalAnalysisEngine()
        self._strategy = strategy_engine or StrategyEvaluationEngine()
        self._news = news_processor or NewsProcessor()

    def run(
        self,
        request: AnalysisRequest,
        *,
        ltf_bars: list[OHLCVBar],
        htf_bars: list[OHLCVBar] | None = None,
        quote: MarketQuote | None = None,
        raw_news: list[RawNewsArticle] | None = None,
        calendar_events: list[EconomicEvent] | None = None,
        fundamentals: EquityFundamentals | None = None,
        data_quality: str = "verified",
    ) -> DecisionReport:
        """Execute steps 1-18 and produce a structured, non-overconfident DecisionReport."""
        # Step 1: Validate request
        ref_time = (
            request.analysis_date.astimezone(UTC)
            if request.analysis_date.tzinfo
            else request.analysis_date.replace(tzinfo=UTC)
        )
        if not ltf_bars:
            raise AnalysisError(
                "Cannot run intelligence pipeline without historical candles.",
                context={"symbol": request.symbol, "timeframe": request.timeframe.value},
            )

        observed_facts: list[str] = []
        calculated_values: list[str] = []
        interpretations: list[str] = []
        hypotheses: list[str] = []
        recommendations: list[str] = []
        missing_info: list[str] = []
        no_trade_conditions: list[str] = []

        # Step 2 & 4: Quote & data freshness validation
        if quote is not None:
            observed_facts.append(
                f"Latest quote for {quote.symbol}: {quote.last_price} "
                f"(provider={quote.attribution.provider}, "
                f"freshness={quote.attribution.freshness.value})."
            )
            if quote.attribution.is_delayed and not request.account.allow_delayed_data:
                no_trade_conditions.append(
                    f"Quote data is {quote.attribution.freshness.value} "
                    f"(delay={quote.attribution.delay_seconds}s) and delayed data is disallowed."
                )
        else:
            missing_info.append("Live MarketQuote not provided; relying on closed OHLCV bars.")

        # Step 3, 7, 8, 9, 10, 11, 12: HTF & LTF Technical Analysis
        closed_ltf, _, _ = prepare_closed_bars(ltf_bars, request.timeframe, as_of=ref_time)
        ltf_report: TechnicalAnalysisReport = self._analysis.analyze_report(
            request.symbol,
            request.timeframe,
            closed_ltf,
            as_of=ref_time,
        )
        htf_tf = request.higher_timeframe or _HTF_DEFAULT_MAP[request.timeframe]
        htf_bias: SignalDirection | None = None
        timeframes_analyzed = [request.timeframe.value]
        if htf_bars:
            htf_report = self._analysis.analyze_report(
                request.symbol, htf_tf, htf_bars, as_of=ref_time
            )
            htf_bias = htf_report.market_structure.direction_bias
            timeframes_analyzed.append(htf_tf.value)
            observed_facts.append(
                f"HTF ({htf_tf.value}) closed bars={htf_report.bars_analyzed}, "
                f"regime={htf_report.trend.value}."
            )
        else:
            missing_info.append(
                f"Higher-timeframe ({htf_tf.value}) candles not provided; HTF alignment unverified."
            )

        ltf_bias = ltf_report.market_structure.direction_bias
        if htf_bias is None:
            htf_alignment = "unverified"
            mtf_agreement_score = 0.5
        elif htf_bias == SignalDirection.NEUTRAL or ltf_bias == SignalDirection.NEUTRAL:
            htf_alignment = "neutral"
            mtf_agreement_score = 0.6
        elif htf_bias == ltf_bias:
            htf_alignment = "aligned"
            mtf_agreement_score = 1.0
        else:
            htf_alignment = "conflicting"
            mtf_agreement_score = 0.2

        observed_facts.append(
            f"LTF ({request.timeframe.value}) closed bars={ltf_report.bars_analyzed}, "
            f"last close={closed_ltf[-1].close}."
        )
        for k in ("rsi_14", "adx_14", "atr_14", "macd_hist", "vwap"):
            if k in ltf_report.indicator_readings:
                calculated_values.append(f"{k}={ltf_report.indicator_readings[k]}")

        missing_info.extend(ltf_report.data_limitations)

        # Low liquidity check
        low_liquidity = (
            ltf_report.volume.average_volume <= 0 or ltf_report.volume.relative_volume < 0.35
        )
        if low_liquidity:
            no_trade_conditions.append(
                f"Low relative volume ({ltf_report.volume.relative_volume:.2f}x) "
                "indicates thin liquidity."
            )

        # Step 5 & 14: News Retrieval & Impact (Phase 13.2 asset-relevant + freshness filtered)
        processed_news: list[ProcessedNewsItem] = []
        relevant_news: list[ProcessedNewsItem] = []
        news_context: list[str] = []
        news_sentiment_score: float | None = None
        news_conflicting = False
        if raw_news:
            processed_news = self._news.process(
                raw_news,
                now=ref_time,
                bars_by_symbol={request.symbol: closed_ltf},
                target_symbol=request.symbol,
                target_asset_class=request.market,
                filter_stale=True,
            )
            relevant_news = [
                item
                for item in processed_news
                if item.relevance_score >= 0.45
                and (
                    request.market in item.market_classes
                    or any(
                        a.upper() in request.symbol.upper() or request.symbol.upper() in a.upper()
                        for a in item.extracted_assets
                    )
                )
            ]
            if relevant_news:
                news_sentiment_score = round(
                    sum(n.sentiment_score * n.relevance_score for n in relevant_news)
                    / max(sum(n.relevance_score for n in relevant_news), 1e-9),
                    4,
                )
                has_bull = any(n.sentiment_label == SentimentLabel.BULLISH for n in relevant_news)
                has_bear = any(n.sentiment_label == SentimentLabel.BEARISH for n in relevant_news)
                news_conflicting = has_bull and has_bear
                for item in relevant_news[:3]:
                    summary_line = (
                        f"News ({item.publisher}, {item.event_type.value}, "
                        f"rel={item.relevance_score:.2f}, {item.sentiment_label.value}): "
                        f"{item.headline}"
                    )
                    observed_facts.append(summary_line)
                    news_context.append(summary_line)
            else:
                missing_info.append(
                    "No fresh, asset-relevant financial news matched this instrument."
                )
        else:
            missing_info.append("Financial news feed not provided.")

        # Step 6: Economic Calendar & Event-Risk Blackout (Phase 13.2 impact intelligence)
        event_blackout = False
        economic_event_context: list[str] = []
        blackout_window = (
            timedelta(hours=2)
            if request.trading_style.value in ("swing", "position")
            else timedelta(minutes=30)
        )
        if calendar_events:
            sym_upper = request.symbol.upper()
            for ev in calendar_events:
                ev_ts = (
                    ev.scheduled_at.astimezone(UTC)
                    if ev.scheduled_at.tzinfo
                    else ev.scheduled_at.replace(tzinfo=UTC)
                )
                detail = CalendarEventDetail(
                    id=ev.id,
                    title=ev.title,
                    country=ev.country,
                    currency=ev.currency,
                    scheduled_at_utc=ev_ts,
                    impact=ev.impact,
                    previous=ev.previous,
                    forecast=ev.forecast,
                    actual=ev.actual,
                )
                assessed = assess_event_impact(detail, target_asset=request.symbol, now=ref_time)
                eff_impact = assessed.impact_classification or ev.impact
                economic_event_context.append(
                    f"{ev.title} ({ev.currency}, {eff_impact.value}): {assessed.impact_explanation}"
                )
                ccy_relevant = ev.currency.upper() in sym_upper or (
                    ev.currency.upper() == "USD"
                    and request.market.value in ("crypto", "commodity", "equity", "index")
                )
                if (
                    eff_impact == EventImpact.HIGH
                    and ccy_relevant
                    and abs(ev_ts - ref_time) <= blackout_window
                ):
                    event_blackout = True
                    no_trade_conditions.append(
                        f"High-impact calendar event '{ev.title}' ({ev.currency}) "
                        "within blackout window."
                    )
        else:
            missing_info.append("Economic calendar events not provided.")

        # Step 13: Fundamental Factors
        if fundamentals is not None:
            observed_facts.append(
                f"Fundamentals ({fundamentals.company_name}): "
                f"P/E={fundamentals.pe_ratio}, EPS={fundamentals.eps}, "
                f"DivYield={fundamentals.dividend_yield_pct}%."
            )
        elif request.market.value == "equity":
            missing_info.append(
                "Equity fundamental metrics (EPS, P/E, earnings date) not provided."
            )

        # Step 15: Strategy Evaluation
        evaluations = self._strategy.evaluate_all(
            ltf_report,
            htf_bias=htf_bias,
            event_blackout_active=event_blackout,
            low_liquidity=low_liquidity,
            asset_class=request.market,
        )
        eligible = [e for e in evaluations if e.eligible]
        preferred_strategy = eligible[0].strategy.name if eligible else None

        # Step 16: Scenarios (Bullish / Bearish / Neutral)
        sup_str = (
            f"{ltf_report.support_resistance['support'][-1]:.4f}"
            if ltf_report.support_resistance.get("support")
            else "recent swing low"
        )
        res_str = (
            f"{ltf_report.support_resistance['resistance'][0]:.4f}"
            if ltf_report.support_resistance.get("resistance")
            else "recent swing high"
        )
        scenarios = ScenarioAnalysis(
            bullish_scenario=(
                f"If buyers hold above {sup_str} and clear {res_str}, "
                "continuation toward higher liquidity targets is favored."
            ),
            bearish_scenario=(
                f"If price loses {sup_str} on expanding volume, "
                "downside rotation toward lower support becomes active."
            ),
            neutral_scenario=(
                f"Consolidation between {sup_str} and {res_str} "
                "without directional follow-through; remain patient."
            ),
        )

        # Step 17: Potential Risk Calculation
        atr_val = ltf_report.indicator_readings.get("atr_14")
        last_close = closed_ltf[-1].close
        max_risk_dollars = round(
            request.account.account_equity * (request.account.max_risk_per_trade_pct / 100.0), 2
        )
        risk_notes: list[str] = []

        # Candidate direction from structure + momentum
        struct_bias = ltf_report.market_structure.direction_bias
        mom_bias = ltf_report.momentum.bias
        candidate_dir = TradeDecision.NO_TRADE

        if struct_bias == SignalDirection.LONG and mom_bias != SignalDirection.SHORT:
            candidate_dir = TradeDecision.LONG
        elif struct_bias == SignalDirection.SHORT and mom_bias != SignalDirection.LONG:
            if request.account.allow_short:
                candidate_dir = TradeDecision.SHORT
            else:
                no_trade_conditions.append("Short selling is disabled in AccountConstraints.")

        if ltf_report.trend == MarketRegime.RANGING and preferred_strategy is None:
            no_trade_conditions.append(
                "Ranging market with no qualified boundary/mean-reversion setup."
            )

        if preferred_strategy is None:
            no_trade_conditions.append("No strategy passed all entry and confirmation rules.")

        if (
            ltf_report.bullish_evidence
            and ltf_report.bearish_evidence
            and candidate_dir == TradeDecision.NO_TRADE
        ):
            no_trade_conditions.append("Conflicting bullish and bearish evidence.")

        suggested_stop: float | None = None
        suggested_tp: float | None = None
        est_rr: float | None = None
        est_units: float | None = None

        if atr_val is not None and atr_val > 0 and candidate_dir != TradeDecision.NO_TRADE:
            stop_dist = atr_val * 1.5
            if candidate_dir == TradeDecision.LONG:
                suggested_stop = round(last_close - stop_dist, 6)
                suggested_tp = round(
                    last_close + stop_dist * max(request.account.min_risk_reward_ratio, 2.0), 6
                )
            else:
                suggested_stop = round(last_close + stop_dist, 6)
                suggested_tp = round(
                    last_close - stop_dist * max(request.account.min_risk_reward_ratio, 2.0), 6
                )
            est_rr = round(abs(suggested_tp - last_close) / stop_dist, 2)
            est_units = round(max_risk_dollars / stop_dist, 4)
            calculated_values.append(
                f"Risk sizing: max_risk=${max_risk_dollars}, "
                f"stop_dist={stop_dist:.4f}, est_units={est_units}"
            )
        else:
            risk_notes.append(
                "ATR(14) unavailable or direction is NO_TRADE; no executable sizing computed."
            )

        # Step 18: Final Decision (NEVER force a trade)
        final_decision = (
            candidate_dir
            if (not no_trade_conditions and preferred_strategy is not None and est_rr is not None)
            else TradeDecision.NO_TRADE
        )

        evidence = list(
            ltf_report.bullish_evidence
            if final_decision == TradeDecision.LONG
            else ltf_report.bearish_evidence
        )
        contradictory = list(
            ltf_report.bearish_evidence
            if final_decision == TradeDecision.LONG
            else ltf_report.bullish_evidence
        )

        interpretations.append(
            f"Regime classified as {ltf_report.trend.value}; "
            f"structure bias={struct_bias.value}, momentum bias={mom_bias.value}."
        )
        if preferred_strategy:
            hypotheses.append(
                f"If {preferred_strategy} conditions hold without macro shock, "
                f"setup targets {est_rr}R payoff."
            )
        else:
            hypotheses.append("Current market evidence does not justify capital risk.")

        if final_decision == TradeDecision.NO_TRADE:
            recommendations.append(
                "NO TRADE: Wait for qualified setup alignment and resolution of blockers."
            )
        else:
            recommendations.append(
                f"Candidate {final_decision.value} via {preferred_strategy}: "
                f"entry~{last_close}, stop={suggested_stop}, target={suggested_tp} ({est_rr}R)."
            )

        reasoning = ReasoningBreakdown(
            observed_facts=observed_facts,
            calculated_values=calculated_values,
            analytical_interpretations=interpretations,
            hypotheses=hypotheses,
            recommendations=recommendations,
        )

        risk_calc = RiskCalculation(
            max_risk_dollars=max_risk_dollars,
            suggested_entry=last_close if final_decision != TradeDecision.NO_TRADE else None,
            suggested_stop_loss=suggested_stop
            if final_decision != TradeDecision.NO_TRADE
            else None,
            suggested_take_profit=suggested_tp
            if final_decision != TradeDecision.NO_TRADE
            else None,
            estimated_risk_reward=est_rr if final_decision != TradeDecision.NO_TRADE else None,
            estimated_position_units=est_units
            if final_decision != TradeDecision.NO_TRADE
            else None,
            risk_notes=risk_notes,
        )

        momentum_score = (
            1.0
            if mom_bias != SignalDirection.NEUTRAL and mom_bias == struct_bias
            else (0.5 if mom_bias == SignalDirection.NEUTRAL else 0.2)
        )
        volume_score = round(min(1.0, max(0.0, ltf_report.volume.relative_volume / 1.5)), 4)
        atr_pct = (atr_val / last_close * 100.0) if (atr_val and last_close > 0) else None
        volatility_score = (
            1.0
            if (atr_pct is not None and atr_pct <= 3.5)
            else (0.6 if atr_pct is not None else 0.5)
        )

        return DecisionReport(
            request=request,
            decision=final_decision,
            market_regime=ltf_report.trend,
            preferred_strategy=preferred_strategy,
            strategy_evaluations=evaluations,
            scenarios=scenarios,
            evidence=evidence or ltf_report.bullish_evidence + ltf_report.bearish_evidence,
            contradictory_evidence=contradictory,
            missing_information=missing_info,
            no_trade_conditions=no_trade_conditions,
            risk_assessment=risk_calc,
            reasoning=reasoning,
            timeframes_analyzed=timeframes_analyzed,
            htf_alignment=htf_alignment,
            indicators_calculated=dict(ltf_report.indicator_readings),
            news_context=news_context,
            economic_event_context=economic_event_context,
            news_available=bool(relevant_news),
            news_sentiment_score=news_sentiment_score,
            news_conflicting=news_conflicting,
            event_blackout_active=event_blackout,
            data_quality=data_quality,
            mtf_agreement_score=mtf_agreement_score,
            momentum_score=momentum_score,
            volume_score=volume_score,
            volatility_score=volatility_score,
        )
