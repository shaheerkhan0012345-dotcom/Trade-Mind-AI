"""Phase 15.5 conversational signal-generation, deduplication, and explanation service."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.logging import get_logger
from trademind.core.models import EconomicEvent, OHLCVBar, Timeframe
from trademind.execution.tracking.tracker import SignalLifecycleStatus, SignalRecord, SignalTracker
from trademind.intelligence.analysis import TechnicalAnalysisEngine
from trademind.intelligence.calendar import build_economic_calendar_report
from trademind.intelligence.indicators import IndicatorEngine
from trademind.intelligence.market_data.normalizer import DataQualityTier, MarketDataNormalizer
from trademind.intelligence.news import NewsProcessor
from trademind.intelligence.signals.generator import TradeSignalGenerator
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import (
    InstrumentSpec,
    PortfolioState,
    StructuredTradeSignal,
)
from trademind.intelligence.skill_router import parse_conversational_intent
from trademind.intelligence.strategy.pipeline import CentralIntelligenceEngine
from trademind.intelligence.strategy.schemas import (
    AccountConstraints,
    AnalysisRequest,
    DecisionReport,
    TradeDecision,
    TradingStyle,
)

logger = get_logger("trademind.intelligence.conversational_signals")


def _to_public_direction(decision: TradeDecision) -> str:
    if decision == TradeDecision.LONG:
        return "BUY"
    if decision == TradeDecision.SHORT:
        return "SELL"
    return "NO_TRADE"


def _validate_signal_levels(signal: StructuredTradeSignal) -> list[str]:
    """Verify directional consistency of entry, stop-loss, and take-profit levels."""
    if signal.direction == TradeDecision.NO_TRADE:
        return []
    errors: list[str] = []
    if signal.entry_price is None or signal.entry_price <= 0:
        errors.append("Missing or non-positive entry_price.")
    if signal.stop_loss is None or signal.stop_loss <= 0:
        errors.append("Missing or non-positive stop_loss.")
    if signal.take_profit_1 is None or signal.take_profit_1 <= 0:
        errors.append("Missing or non-positive take_profit_1.")
    if errors:
        return errors

    assert signal.entry_price is not None
    assert signal.stop_loss is not None
    assert signal.take_profit_1 is not None

    if signal.direction == TradeDecision.LONG:
        if signal.stop_loss >= signal.entry_price:
            errors.append("Invalid LONG stop_loss: must be below entry_price.")
        if signal.take_profit_1 <= signal.entry_price:
            errors.append("Invalid LONG take_profit_1: must be above entry_price.")
    elif signal.direction == TradeDecision.SHORT:
        if signal.stop_loss <= signal.entry_price:
            errors.append("Invalid SHORT stop_loss: must be above entry_price.")
        if signal.take_profit_1 >= signal.entry_price:
            errors.append("Invalid SHORT take_profit_1: must be below entry_price.")
    return errors


class NoTradeExplanation(BaseModel):
    """Structured explanation of why a request produced NO_TRADE."""

    strategies_evaluated: list[str] = Field(default_factory=list)
    failed_conditions: list[str] = Field(default_factory=list)
    data_insufficiency: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    risk_rejections: list[str] = Field(default_factory=list)
    reassessment_conditions: list[str] = Field(default_factory=list)


class ConversationalSignalResponse(BaseModel):
    """Complete Phase 15.5 signal-generation output."""

    status: str  # generated | deduplicated | rejected | clarification_needed | failed
    signal_id: str | None = None
    market: str | None = None
    instrument: str | None = None
    timeframe: str | None = None
    direction: str = "NO_TRADE"  # BUY | SELL | NO_TRADE
    timestamp: datetime | None = None
    reference_price: float | None = None
    proposed_entry_range: list[float] | None = None
    stop_loss: float | None = None
    take_profit_levels: list[float] = Field(default_factory=list)
    position_size: float = 0.0
    risk_pct: float = 0.0
    estimated_max_loss: float = 0.0
    risk_reward_ratio: float | None = None
    strategy: str | None = None
    strategy_comparisons: list[dict[str, Any]] = Field(default_factory=list)
    technical_evidence: list[str] = Field(default_factory=list)
    news_context: list[str] = Field(default_factory=list)
    confidence: dict[str, Any] | None = None
    signal_expiry: datetime | None = None
    invalidation_conditions: list[str] = Field(default_factory=list)
    no_trade_explanation: NoTradeExplanation | None = None
    deduplicated: bool = False
    executable_proposal_allowed: bool = False
    estimate_disclaimer: str = (
        "All levels, position sizes, risk figures, and confidence scores are "
        "analytical estimates, not guaranteed market outcomes."
    )
    clarification_question: str | None = None
    limitations: list[str] = Field(default_factory=list)


class SignalExplanationResponse(BaseModel):
    """Structured answer to conversational signal-explanation queries."""

    found: bool
    signal_id: str | None = None
    instrument: str | None = None
    direction: str | None = None
    expired: bool = False
    focus: str = "summary"
    answer: str
    supporting_evidence: list[str] = Field(default_factory=list)
    strategies_evaluated: list[str] = Field(default_factory=list)
    rejection_reasons: list[str] = Field(default_factory=list)
    estimated_max_loss: float | None = None


class ConversationalSignalService:
    """Orchestrates validated signal generation, persistence, deduplication, and explanation."""

    def __init__(
        self,
        *,
        market_adapter: Any | None = None,
        news_adapter: Any | None = None,
        calendar_adapter: Any | None = None,
        state_dir: str | Path = "data",
        risk_engine: RiskManagementEngine | None = None,
        pipeline: CentralIntelligenceEngine | None = None,
        signal_generator: TradeSignalGenerator | None = None,
    ) -> None:
        self._market = market_adapter
        self._news = news_adapter
        self._calendar = calendar_adapter
        self._state_dir = Path(state_dir)
        self._normalizer = MarketDataNormalizer()
        self._indicator_engine = IndicatorEngine()
        self._analysis_engine = TechnicalAnalysisEngine(self._indicator_engine)
        self._news_processor = NewsProcessor()
        self._pipeline = pipeline or CentralIntelligenceEngine(
            analysis_engine=self._analysis_engine,
            news_processor=self._news_processor,
        )
        self._risk = risk_engine or RiskManagementEngine()
        self._signal_gen = signal_generator or TradeSignalGenerator(self._risk)

    def _tracker_path(self) -> Path:
        return self._state_dir / "signal_tracker.json"

    def _load_tracker(self) -> SignalTracker:
        path = self._tracker_path()
        return SignalTracker.load(path) if path.is_file() else SignalTracker()

    def _save_tracker(self, tracker: SignalTracker) -> None:
        self._state_dir.mkdir(parents=True, exist_ok=True)
        tracker.save(self._tracker_path())

    def _expire_stale_records(self, tracker: SignalTracker, now: datetime) -> bool:
        changed = False
        for rec in tracker.list_records():
            if rec.expires_at <= now and rec.lifecycle_status not in (
                SignalLifecycleStatus.EXPIRED,
                SignalLifecycleStatus.CLOSED,
                SignalLifecycleStatus.CANCELLED,
            ):
                rec.lifecycle_status = SignalLifecycleStatus.EXPIRED
                changed = True
        return changed

    def generate_signal_from_request(
        self,
        query: str,
        *,
        timeframe_override: Timeframe | None = None,
        limit: int = 100,
        account_equity: float = 100_000.0,
        max_risk_pct: float = 1.0,
        now: datetime | None = None,
    ) -> ConversationalSignalResponse:
        """Execute the 13-step signal generation, validation, persistence, and explanation flow."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        parsed = parse_conversational_intent(query)
        if parsed.needs_clarification or not parsed.resolved_requests:
            return ConversationalSignalResponse(
                status="clarification_needed",
                clarification_question=parsed.clarification_question
                or "Please specify an instrument and timeframe to evaluate.",
            )

        req_meta = parsed.resolved_requests[0]
        tf = timeframe_override or req_meta.timeframe
        symbol = req_meta.symbol
        asset_class = req_meta.asset_class

        if self._market is None or not hasattr(self._market, "fetch_ohlcv"):
            return ConversationalSignalResponse(
                status="failed",
                market=asset_class.value,
                instrument=symbol,
                timeframe=tf.value,
                limitations=["No OHLCV-capable market data adapter configured."],
            )

        provider_name = getattr(self._market, "provider_name", "unknown")
        try:
            raw_bars: list[OHLCVBar] = self._market.fetch_ohlcv(symbol, tf, limit=limit)
        except Exception as exc:
            return ConversationalSignalResponse(
                status="failed",
                market=asset_class.value,
                instrument=symbol,
                timeframe=tf.value,
                limitations=[f"Market data retrieval failed: {exc}"],
            )

        norm = self._normalizer.normalize(
            raw_bars, asset_class=asset_class, provider=provider_name, now=ref_now
        )
        if norm.quality_tier in (DataQualityTier.MISSING, DataQualityTier.INVALID):
            return ConversationalSignalResponse(
                status="rejected",
                market=asset_class.value,
                instrument=symbol,
                timeframe=tf.value,
                direction="NO_TRADE",
                timestamp=ref_now,
                no_trade_explanation=NoTradeExplanation(
                    data_insufficiency=[
                        f"Market data quality is {norm.quality_tier.value}; signal blocked."
                    ],
                    reassessment_conditions=[
                        "Retry once valid closed OHLCV candles are available."
                    ],
                ),
                limitations=list(norm.issues),
            )

        bars = [c.to_ohlcv_bar() for c in norm.candles]
        ref_price = bars[-1].close
        data_ts = bars[-1].timestamp

        # Never generate BUY/SELL from stale data
        if norm.quality_tier == DataQualityTier.STALE:
            return ConversationalSignalResponse(
                status="rejected",
                market=asset_class.value,
                instrument=symbol,
                timeframe=tf.value,
                direction="NO_TRADE",
                timestamp=data_ts,
                reference_price=ref_price,
                no_trade_explanation=NoTradeExplanation(
                    data_insufficiency=["Market data is STALE; BUY/SELL signal blocked."],
                    reassessment_conditions=[
                        "Wait for fresh market candles within staleness bounds."
                    ],
                ),
                limitations=[*list(norm.issues), "Stale data cannot justify a trade signal."],
            )

        # Optional news & calendar context
        raw_news = []
        processed_news = []
        limitations = list(req_meta.limitations) + list(norm.issues)
        if self._news is not None and hasattr(self._news, "fetch_news"):
            try:
                raw_news = self._news.fetch_news(symbols=[symbol], limit=10)
                processed_news = self._news_processor.process(
                    raw_news, now=ref_now, target_symbol=symbol, target_asset_class=asset_class
                )
            except Exception as exc:
                limitations.append(f"News retrieval failed: {exc}")
        else:
            limitations.append("News adapter not configured.")

        raw_cal: list[EconomicEvent] = []
        if self._calendar is not None and hasattr(self._calendar, "fetch_details"):
            try:
                end = ref_now + timedelta(days=7)
                details = self._calendar.fetch_details(ref_now, end)
                cal_rep = build_economic_calendar_report(details, ref_now, end)
                raw_cal = [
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
                    for ev in cal_rep.events
                ]
            except Exception as exc:
                limitations.append(f"Calendar retrieval failed: {exc}")

        req = AnalysisRequest(
            symbol=symbol,
            market=asset_class,
            exchange=provider_name,
            trading_style=TradingStyle.INTRADAY,
            timeframe=tf,
            account=AccountConstraints(
                account_equity=account_equity,
                max_risk_per_trade_pct=max_risk_pct,
            ),
            analysis_date=data_ts,
        )
        decision: DecisionReport = self._pipeline.run(
            req,
            ltf_bars=bars,
            raw_news=raw_news,
            calendar_events=raw_cal,
            data_quality=norm.quality_tier.value,
        )
        sig = self._signal_gen.generate_from_decision(
            decision,
            spec=InstrumentSpec(symbol=symbol, asset_class=asset_class),
            portfolio=PortfolioState(account_equity=account_equity),
            exchange_or_provider=provider_name,
            news_items=processed_news,
            atr_value=decision.indicators_calculated.get("atr_14"),
        )

        # Level validation (never bypass broken levels)
        level_errors = _validate_signal_levels(sig)
        if level_errors:
            sig = sig.model_copy(
                update={
                    "direction": TradeDecision.NO_TRADE,
                    "entry_price": None,
                    "entry_zone": None,
                    "stop_loss": None,
                    "take_profit_1": None,
                    "take_profit_2": None,
                    "take_profit_3": None,
                    "position_size": 0.0,
                    "risk_amount": 0.0,
                    "invalidation_conditions": list(sig.invalidation_conditions) + level_errors,
                }
            )

        # Deduplication & expiry cleanup in SignalTracker
        tracker = self._load_tracker()
        expired_changed = self._expire_stale_records(tracker, ref_now)
        for existing in tracker.list_records():
            if (
                existing.symbol == symbol
                and existing.timeframe == tf
                and existing.direction == sig.direction
                and existing.generated_at == data_ts
                and existing.expires_at > ref_now
                and existing.lifecycle_status != SignalLifecycleStatus.EXPIRED
            ):
                if expired_changed:
                    self._save_tracker(tracker)
                return self._format_response(
                    sig=sig,
                    decision=decision,
                    ref_price=ref_price,
                    account_equity=account_equity,
                    limitations=limitations,
                    signal_id_override=existing.signal_id,
                    deduplicated=True,
                )

        is_trade = sig.direction != TradeDecision.NO_TRADE and sig.position_size > 0
        tracker.record_signal(
            sig,
            market_regime=decision.market_regime,
            strategies_evaluated=[e.strategy.name for e in decision.strategy_evaluations],
            rejection_reasons=list(sig.invalidation_conditions) if not is_trade else [],
            risk_validation="APPROVED" if is_trade else "REJECTED_OR_NO_TRADE",
            execution_status="NOT_SUBMITTED",
        )
        self._save_tracker(tracker)

        return self._format_response(
            sig=sig,
            decision=decision,
            ref_price=ref_price,
            account_equity=account_equity,
            limitations=limitations,
            deduplicated=False,
        )

    def _format_response(
        self,
        *,
        sig: StructuredTradeSignal,
        decision: DecisionReport,
        ref_price: float,
        account_equity: float,
        limitations: list[str],
        signal_id_override: str | None = None,
        deduplicated: bool = False,
    ) -> ConversationalSignalResponse:
        pub_dir = _to_public_direction(sig.direction)
        is_trade = pub_dir in ("BUY", "SELL") and sig.position_size > 0

        strat_rows = [
            {
                "strategy": ev.strategy.name,
                "eligible": ev.eligible,
                "fit_score": ev.fit_score,
                "matched_conditions": ev.matched_conditions,
                "failed_conditions": ev.failed_conditions,
            }
            for ev in decision.strategy_evaluations
        ]

        no_trade_exp: NoTradeExplanation | None = None
        if not is_trade:
            failed_conds = [
                f"{ev.strategy.name}: {'; '.join(ev.failed_conditions)}"
                for ev in decision.strategy_evaluations
                if ev.failed_conditions
            ]
            no_trade_exp = NoTradeExplanation(
                strategies_evaluated=[ev.strategy.name for ev in decision.strategy_evaluations],
                failed_conditions=failed_conds,
                data_insufficiency=list(decision.missing_information),
                conflicting_evidence=list(decision.contradictory_evidence),
                risk_rejections=list(sig.invalidation_conditions),
                reassessment_conditions=[
                    "Reassess on next closed candle once strategy alignment "
                    "and R/R >= policy minimum."
                ],
            )

        tps = [
            tp for tp in (sig.take_profit_1, sig.take_profit_2, sig.take_profit_3) if tp is not None
        ]
        risk_pct = (
            round((sig.risk_amount / account_equity) * 100.0, 4) if account_equity > 0 else 0.0
        )

        return ConversationalSignalResponse(
            status="deduplicated" if deduplicated else ("generated" if is_trade else "rejected"),
            signal_id=signal_id_override or sig.signal_id,
            market=sig.market_type.value,
            instrument=sig.asset,
            timeframe=sig.timeframe.value,
            direction=pub_dir,
            timestamp=sig.data_timestamp,
            reference_price=ref_price,
            proposed_entry_range=list(sig.entry_zone) if sig.entry_zone else None,
            stop_loss=sig.stop_loss,
            take_profit_levels=tps,
            position_size=sig.position_size,
            risk_pct=risk_pct,
            estimated_max_loss=sig.risk_amount,
            risk_reward_ratio=sig.risk_reward,
            strategy=sig.strategy_name,
            strategy_comparisons=strat_rows,
            technical_evidence=list(sig.supporting_technical_evidence),
            news_context=list(sig.supporting_news_evidence),
            confidence=sig.confidence_assessment.model_dump(mode="json") if is_trade else None,
            signal_expiry=sig.signal_expiry,
            invalidation_conditions=list(sig.invalidation_conditions),
            no_trade_explanation=no_trade_exp,
            deduplicated=deduplicated,
            executable_proposal_allowed=is_trade,
            limitations=list(dict.fromkeys(limitations + list(sig.data_limitations))),
        )

    def explain_signal_request(
        self,
        query: str,
        *,
        signal_id: str | None = None,
        now: datetime | None = None,
    ) -> SignalExplanationResponse:
        """Answer conversational signal-explanation queries from persisted tracker state."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        tracker = self._load_tracker()
        if self._expire_stale_records(tracker, ref_now):
            self._save_tracker(tracker)

        records = sorted(tracker.list_records(), key=lambda r: r.generated_at, reverse=True)
        target: SignalRecord | None = (
            next((r for r in records if r.signal_id == signal_id), None)
            if signal_id
            else (records[0] if records else None)
        )
        if target is None:
            return SignalExplanationResponse(
                found=False,
                focus="missing",
                answer="No matching signal record found in the signal tracker.",
            )

        pub_dir = _to_public_direction(target.direction)
        expired = (
            target.expires_at <= ref_now or target.lifecycle_status == SignalLifecycleStatus.EXPIRED
        )
        low = query.lower()

        if "invalidat" in low:
            focus = "invalidation"
            answer = "; ".join(target.rejection_reasons) or (
                f"Setup invalidates if price violates stop-loss ({target.stop_loss}) "
                f"or signal expires at {target.expires_at.isoformat()}."
            )
        elif "maximum" in low and "loss" in low:
            focus = "max_loss"
            if target.entry_price and target.stop_loss:
                unit_risk = abs(target.entry_price - target.stop_loss)
                answer = (
                    f"Stop distance per unit is {unit_risk:.4f} (entry {target.entry_price} "
                    f"to stop {target.stop_loss}); total loss is capped by configured account risk."
                )
            else:
                answer = f"Signal {target.signal_id} is {pub_dir}; no open-position risk was sized."
        elif "stop loss" in low or "stop-loss" in low:
            focus = "stop_loss_methodology"
            answer = (
                f"Stop-loss ({target.stop_loss}) was derived from market structure / "
                f"ATR volatility under {target.strategy} ({target.market_regime.value} regime)."
                if target.stop_loss is not None
                else f"No stop-loss was set because signal {target.signal_id} "
                f"resolved to {pub_dir}."
            )
        elif "compare" in low and "strateg" in low:
            focus = "compare_strategies"
            answer = (
                f"Evaluated strategies: {', '.join(target.strategies_evaluated) or 'none'}. "
                f"Selected: {target.strategy}."
            )
        elif "reject" in low or pub_dir == "NO_TRADE":
            focus = "why_rejected"
            reasons = "; ".join(target.rejection_reasons) or "Strategy/risk criteria not met."
            answer = f"Signal {target.signal_id} ({target.symbol}) is {pub_dir}: {reasons}"
        else:
            focus = "summary"
            ev_txt = "; ".join(target.supporting_evidence[:3]) or "No supporting evidence logged."
            answer = (
                f"Signal {target.signal_id} for {target.symbol} ({target.timeframe.value}) is "
                f"{pub_dir} via {target.strategy}. Evidence: {ev_txt}"
            )

        if expired:
            answer += f" [EXPIRED at {target.expires_at.isoformat()}; do not treat as active.]"

        return SignalExplanationResponse(
            found=True,
            signal_id=target.signal_id,
            instrument=target.symbol,
            direction=pub_dir,
            expired=expired,
            focus=focus,
            answer=answer,
            supporting_evidence=list(target.supporting_evidence),
            strategies_evaluated=list(target.strategies_evaluated),
            rejection_reasons=list(target.rejection_reasons),
        )
