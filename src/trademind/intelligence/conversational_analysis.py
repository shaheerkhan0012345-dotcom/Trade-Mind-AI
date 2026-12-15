"""Phase 15.4 conversational market-analysis orchestration workflow."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.exceptions import TradeMindError
from trademind.core.logging import get_logger
from trademind.core.models import (
    AssetClass,
    EconomicEvent,
    EventImpact,
    OHLCVBar,
    Timeframe,
)
from trademind.intelligence.analysis import TechnicalAnalysisEngine
from trademind.intelligence.calendar import build_economic_calendar_report
from trademind.intelligence.indicators import IndicatorEngine
from trademind.intelligence.market_data.normalizer import DataQualityTier, MarketDataNormalizer
from trademind.intelligence.market_data.resolver import ResolvedMarketRequest
from trademind.intelligence.news import NewsProcessor
from trademind.intelligence.signals.generator import TradeSignalGenerator
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import InstrumentSpec, PortfolioState
from trademind.intelligence.skill_router import (
    ConversationalIntent,
    ParsedSkillRequest,
    parse_conversational_intent,
)
from trademind.intelligence.strategy.pipeline import CentralIntelligenceEngine
from trademind.intelligence.strategy.schemas import (
    AccountConstraints,
    AnalysisRequest,
    TradingStyle,
)

logger = get_logger("trademind.intelligence.conversational_analysis")

_HIGHER_TF_MAP: dict[Timeframe, Timeframe] = {
    Timeframe.M1: Timeframe.M15,
    Timeframe.M5: Timeframe.H1,
    Timeframe.M15: Timeframe.H1,
    Timeframe.M30: Timeframe.H4,
    Timeframe.H1: Timeframe.H4,
    Timeframe.H4: Timeframe.D1,
    Timeframe.D1: Timeframe.W1,
}

_MARKET_SCAN_WATCHLIST: dict[AssetClass, list[str]] = {
    AssetClass.CRYPTO: ["BTCUSDT", "ETHUSDT"],
    AssetClass.FOREX: ["EURUSD", "GBPUSD"],
    AssetClass.EQUITY: ["AAPL", "MSFT"],
    AssetClass.INDEX: ["SPX", "NDX"],
    AssetClass.COMMODITY: ["GC", "CL"],
}


class AnalysisConclusion(BaseModel):
    """Explicit separation between measured facts and analytical interpretation."""

    decision: str
    measured_facts: list[str] = Field(default_factory=list)
    interpretation: list[str] = Field(default_factory=list)


class MarketAnalysisOutput(BaseModel):
    """Structured Phase 15.4 market-analysis report."""

    market: str
    instrument: str
    reference_price: float | None = None
    price_timestamp: datetime | None = None
    data_quality: str
    timeframe: str
    higher_timeframe: str | None = None
    market_condition: str
    trend_direction: str
    momentum: dict[str, Any] = Field(default_factory=dict)
    volatility: dict[str, Any] = Field(default_factory=dict)
    important_price_levels: dict[str, list[float]] = Field(default_factory=dict)
    market_structure: dict[str, Any] = Field(default_factory=dict)
    indicators: dict[str, float] = Field(default_factory=dict)
    multi_timeframe: dict[str, Any] = Field(default_factory=dict)
    strategy_evaluations: list[dict[str, Any]] = Field(default_factory=list)
    news_context: list[dict[str, Any]] = Field(default_factory=list)
    economic_event_warnings: list[str] = Field(default_factory=list)
    risk_context: dict[str, Any] = Field(default_factory=dict)
    conclusion: AnalysisConclusion
    limitations: list[str] = Field(default_factory=list)


class ConversationalWorkflowResult(BaseModel):
    """Top-level result returned by ConversationalMarketAnalyzer."""

    status: str  # completed | clarification_needed | limited | failed
    intent: ConversationalIntent
    parsed_request: ParsedSkillRequest
    analyses: list[MarketAnalysisOutput] = Field(default_factory=list)
    comparison_summary: dict[str, Any] | None = None
    clarification_question: str | None = None
    limitations: list[str] = Field(default_factory=list)


class ConversationalMarketAnalyzer:
    """Orchestrates natural-language market analysis using existing TradeMind engines."""

    def __init__(
        self,
        *,
        market_adapter: Any | None = None,
        news_adapter: Any | None = None,
        calendar_adapter: Any | None = None,
    ) -> None:
        self._market = market_adapter
        self._news = news_adapter
        self._calendar = calendar_adapter
        self._normalizer = MarketDataNormalizer()
        self._indicator_engine = IndicatorEngine()
        self._analysis_engine = TechnicalAnalysisEngine(self._indicator_engine)
        self._news_processor = NewsProcessor()
        self._pipeline = CentralIntelligenceEngine(
            analysis_engine=self._analysis_engine,
            news_processor=self._news_processor,
        )
        self._signal_gen = TradeSignalGenerator()
        self._risk_engine = RiskManagementEngine()

    def analyze_request(
        self,
        query: str,
        *,
        timeframe_override: Timeframe | None = None,
        include_higher_timeframe: bool = True,
        limit: int = 100,
        account_equity: float = 100_000.0,
        max_risk_pct: float = 1.0,
        now: datetime | None = None,
    ) -> ConversationalWorkflowResult:
        """Execute the 14-step conversational analysis workflow."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        parsed = parse_conversational_intent(query)

        if parsed.needs_clarification or parsed.intent == ConversationalIntent.CLARIFICATION_NEEDED:
            return ConversationalWorkflowResult(
                status="clarification_needed",
                intent=parsed.intent,
                parsed_request=parsed,
                clarification_question=parsed.clarification_question,
            )

        if self._market is None or not hasattr(self._market, "fetch_ohlcv"):
            return ConversationalWorkflowResult(
                status="failed",
                intent=parsed.intent,
                parsed_request=parsed,
                limitations=["No OHLCV-capable market data adapter is configured."],
            )

        targets: list[ResolvedMarketRequest] = list(parsed.resolved_requests)
        if parsed.intent == ConversationalIntent.SCAN_MARKET and parsed.market_category is not None:
            from trademind.intelligence.market_data.resolver import resolve_conversational_request

            for sym in _MARKET_SCAN_WATCHLIST.get(parsed.market_category, []):
                targets.append(resolve_conversational_request(sym))

        if not targets:
            return ConversationalWorkflowResult(
                status="clarification_needed",
                intent=parsed.intent,
                parsed_request=parsed,
                clarification_question=(
                    "Please specify an instrument or market to analyze "
                    "(e.g. BTCUSDT, EURUSD, AAPL, SPX, or gold)."
                ),
            )

        analyses: list[MarketAnalysisOutput] = []
        workflow_limits: list[str] = []
        for req_meta in targets:
            tf = timeframe_override or req_meta.timeframe
            try:
                out = self._analyze_single(
                    symbol=req_meta.symbol,
                    asset_class=req_meta.asset_class,
                    timeframe=tf,
                    include_higher_timeframe=include_higher_timeframe,
                    limit=limit,
                    account_equity=account_equity,
                    max_risk_pct=max_risk_pct,
                    instrument_limitations=req_meta.limitations,
                    now=ref_now,
                )
                analyses.append(out)
            except Exception as exc:
                logger.warning("Analysis failed for %s: %s", req_meta.symbol, exc)
                workflow_limits.append(f"{req_meta.symbol}: {exc}")

        if not analyses:
            return ConversationalWorkflowResult(
                status="failed",
                intent=parsed.intent,
                parsed_request=parsed,
                limitations=workflow_limits
                or ["Analysis could not be completed for target symbols."],
            )

        comp: dict[str, Any] | None = None
        if parsed.intent == ConversationalIntent.COMPARE_INSTRUMENTS and len(analyses) >= 2:
            comp = {
                "instruments": [a.instrument for a in analyses],
                "comparison": [
                    {
                        "instrument": a.instrument,
                        "reference_price": a.reference_price,
                        "timeframe": a.timeframe,
                        "trend_direction": a.trend_direction,
                        "rsi_14": a.indicators.get("rsi_14"),
                        "adx_14": a.indicators.get("adx_14"),
                        "decision": a.conclusion.decision,
                    }
                    for a in analyses
                ],
            }

        has_stale = any(a.data_quality == DataQualityTier.STALE.value for a in analyses)
        return ConversationalWorkflowResult(
            status="limited" if (has_stale or workflow_limits) else "completed",
            intent=parsed.intent,
            parsed_request=parsed,
            analyses=analyses,
            comparison_summary=comp,
            limitations=workflow_limits,
        )

    def _analyze_single(
        self,
        *,
        symbol: str,
        asset_class: AssetClass,
        timeframe: Timeframe,
        include_higher_timeframe: bool,
        limit: int,
        account_equity: float,
        max_risk_pct: float,
        instrument_limitations: list[str],
        now: datetime,
    ) -> MarketAnalysisOutput:
        market_adapter = self._market
        assert market_adapter is not None
        provider_name = getattr(market_adapter, "provider_name", "unknown")
        raw_bars: list[OHLCVBar] = market_adapter.fetch_ohlcv(symbol, timeframe, limit=limit)
        norm = self._normalizer.normalize(
            raw_bars, asset_class=asset_class, provider=provider_name, now=now
        )
        if norm.quality_tier in (DataQualityTier.MISSING, DataQualityTier.INVALID):
            raise TradeMindError(
                f"Market data for {symbol} ({timeframe.value}) is {norm.quality_tier.value}.",
                context={"symbol": symbol, "quality": norm.quality_tier.value},
            )

        ltf_bars = [c.to_ohlcv_bar() for c in norm.candles]
        ltf_report = self._analysis_engine.analyze_report(symbol, timeframe, ltf_bars, as_of=now)

        limitations = (
            list(instrument_limitations) + list(norm.issues) + list(ltf_report.data_limitations)
        )
        if norm.quality_tier == DataQualityTier.STALE:
            limitations.append("Primary timeframe market data is STALE; conclusions are limited.")

        # Optional higher-timeframe analysis (kept strictly separate from LTF bars)
        htf_tf = _HIGHER_TF_MAP.get(timeframe) if include_higher_timeframe else None
        htf_bars: list[OHLCVBar] | None = None
        mtf_summary: dict[str, Any] = {
            timeframe.value: {
                "trend": ltf_report.trend.value,
                "bars_analyzed": ltf_report.bars_analyzed,
            }
        }
        if htf_tf is not None:
            htf_label = htf_tf.value
            try:
                raw_htf = market_adapter.fetch_ohlcv(symbol, htf_tf, limit=limit)
                norm_htf = self._normalizer.normalize(
                    raw_htf, asset_class=asset_class, provider=provider_name, now=now
                )
                if norm_htf.quality_tier not in (DataQualityTier.MISSING, DataQualityTier.INVALID):
                    htf_bars = [c.to_ohlcv_bar() for c in norm_htf.candles]
                    htf_rep = self._analysis_engine.analyze_report(
                        symbol, htf_tf, htf_bars, as_of=now
                    )
                    mtf_summary[htf_label] = {
                        "trend": htf_rep.trend.value,
                        "bars_analyzed": htf_rep.bars_analyzed,
                    }
                else:
                    limitations.append(
                        f"Higher timeframe {htf_label} data unavailable "
                        f"({norm_htf.quality_tier.value})."
                    )
                    htf_tf = None
            except Exception as exc:
                limitations.append(f"Higher timeframe {htf_label} retrieval failed: {exc}")
                htf_tf = None

        # News intelligence (optional, degrades gracefully)
        news_items_out: list[dict[str, Any]] = []
        raw_news = []
        if self._news is not None and hasattr(self._news, "fetch_news"):
            try:
                raw_news = self._news.fetch_news(symbols=[symbol], limit=10)
                processed_news = self._news_processor.process(
                    raw_news, now=now, target_symbol=symbol, target_asset_class=asset_class
                )
                news_items_out = [
                    {
                        "headline": it.headline,
                        "publisher": it.publisher,
                        "published_at": it.published_at.isoformat(),
                        "category": it.category.value,
                        "sentiment": it.sentiment_label.value,
                        "relevance_score": it.relevance_score,
                        "url": it.url,
                    }
                    for it in processed_news[:5]
                ]
            except Exception as exc:
                limitations.append(f"News retrieval failed: {exc}")
        else:
            limitations.append("News adapter not configured; news context unavailable.")

        # Economic calendar intelligence (optional, degrades gracefully)
        econ_warnings: list[str] = []
        raw_cal: list[EconomicEvent] = []
        if self._calendar is not None:
            try:
                end = now + timedelta(days=7)
                if hasattr(self._calendar, "fetch_details"):
                    details = self._calendar.fetch_details(now, end)
                    cal_rep = build_economic_calendar_report(details, now, end)
                    for ev in cal_rep.events:
                        raw_cal.append(
                            EconomicEvent(
                                id=ev.id,
                                title=ev.title,
                                country=ev.country,
                                currency=ev.currency,
                                scheduled_at=ev.scheduled_at_utc,
                                impact=ev.impact,
                                actual=ev.actual,
                                forecast=ev.forecast,
                                previous=ev.previous,
                            )
                        )
                        if ev.impact == EventImpact.HIGH:
                            econ_warnings.append(
                                f"HIGH impact: {ev.title} ({ev.currency}) at "
                                f"{ev.scheduled_at_utc.isoformat()}"
                            )
                    limitations.extend(cal_rep.data_limitations)
                elif hasattr(self._calendar, "fetch_events"):
                    raw_cal = list(self._calendar.fetch_events(now, end))
                    for econ_ev in raw_cal:
                        if getattr(econ_ev, "impact", None) == EventImpact.HIGH:
                            econ_warnings.append(
                                f"HIGH impact: {econ_ev.title} at "
                                f"{econ_ev.scheduled_at.isoformat()}"
                            )
            except Exception as exc:
                limitations.append(f"Economic calendar retrieval failed: {exc}")
        else:
            limitations.append(
                "Economic calendar adapter not configured; macro schedule unavailable."
            )

        # Central intelligence pipeline + signal/risk evaluation
        req = AnalysisRequest(
            symbol=symbol,
            market=asset_class,
            exchange=provider_name,
            trading_style=TradingStyle.INTRADAY,
            timeframe=timeframe,
            account=AccountConstraints(
                account_equity=account_equity,
                max_risk_per_trade_pct=max_risk_pct,
            ),
            analysis_date=now,
        )
        decision = self._pipeline.run(
            req,
            ltf_bars=ltf_bars,
            htf_bars=htf_bars,
            raw_news=raw_news,
            calendar_events=raw_cal,
            data_quality=norm.quality_tier.value,
        )
        signal = self._signal_gen.generate_from_decision(
            decision,
            spec=InstrumentSpec(symbol=symbol, asset_class=asset_class),
            portfolio=PortfolioState(account_equity=account_equity),
            exchange_or_provider=provider_name,
            atr_value=decision.indicators_calculated.get("atr_14"),
        )

        ref_price = ltf_bars[-1].close
        price_ts = ltf_bars[-1].timestamp
        atr_val = ltf_report.indicator_readings.get("atr_14")
        bb_upper = ltf_report.indicator_readings.get("bb_upper")
        bb_lower = ltf_report.indicator_readings.get("bb_lower")

        measured_facts = [
            f"Last closed {timeframe.value} candle close: {ref_price:.4f} "
            f"at {price_ts.isoformat()}.",
            f"Bars analyzed: {ltf_report.bars_analyzed} (quality: {norm.quality_tier.value}).",
        ]
        if "rsi_14" in ltf_report.indicator_readings:
            measured_facts.append(f"RSI(14): {ltf_report.indicator_readings['rsi_14']:.2f}.")
        if "adx_14" in ltf_report.indicator_readings:
            measured_facts.append(f"ADX(14): {ltf_report.indicator_readings['adx_14']:.2f}.")
        if atr_val is not None:
            measured_facts.append(f"ATR(14): {atr_val:.4f}.")

        interpretation = list(ltf_report.bullish_evidence) + list(ltf_report.bearish_evidence)
        if not interpretation:
            interpretation.append(
                "No strong directional edge detected from current structure/indicators."
            )

        return MarketAnalysisOutput(
            market=asset_class.value,
            instrument=symbol,
            reference_price=ref_price,
            price_timestamp=price_ts,
            data_quality=norm.quality_tier.value,
            timeframe=timeframe.value,
            higher_timeframe=htf_tf.value if htf_tf else None,
            market_condition=decision.market_regime,
            trend_direction=ltf_report.trend.value,
            momentum=ltf_report.momentum.model_dump(mode="json"),
            volatility={
                "atr_14": atr_val,
                "bb_upper": bb_upper,
                "bb_lower": bb_lower,
                "atr_pct_of_price": (atr_val / ref_price * 100.0)
                if atr_val and ref_price
                else None,
            },
            important_price_levels=ltf_report.support_resistance,
            market_structure={
                "price_action": ltf_report.market_structure.model_dump(mode="json"),
                "smc": ltf_report.smc.model_dump(mode="json"),
                "liquidity_observations": ltf_report.liquidity_observations,
            },
            indicators=ltf_report.indicator_readings,
            multi_timeframe=mtf_summary,
            strategy_evaluations=[
                {
                    "strategy": ev.strategy.name,
                    "eligible": ev.eligible,
                    "fit_score": ev.fit_score,
                    "matched_conditions": ev.matched_conditions,
                    "failed_conditions": ev.failed_conditions,
                }
                for ev in decision.strategy_evaluations
            ],
            news_context=news_items_out,
            economic_event_warnings=econ_warnings,
            risk_context={
                "account_equity": account_equity,
                "max_risk_pct": max_risk_pct,
                "proposed_direction": signal.direction.value,
                "position_size": signal.position_size,
                "risk_amount": signal.risk_amount,
                "stop_loss": signal.stop_loss,
                "take_profit_1": signal.take_profit_1,
                "invalidation_conditions": signal.invalidation_conditions,
            },
            conclusion=AnalysisConclusion(
                decision=signal.direction.value,
                measured_facts=measured_facts,
                interpretation=interpretation,
            ),
            limitations=list(dict.fromkeys(limitations)),
        )
