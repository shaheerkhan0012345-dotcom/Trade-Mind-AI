"""Controlled automated paper-trading monitor with state persistence and recovery."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.config import Settings
from trademind.core.logging import get_logger
from trademind.core.models import AssetClass, EconomicEvent, Timeframe
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.execution.tracking.tracker import SignalTracker
from trademind.intelligence.calendar.store import CalendarStore
from trademind.intelligence.market_data.normalizer import (
    DataQualityTier,
    MarketDataNormalizer,
)
from trademind.intelligence.news.schemas import RawNewsArticle
from trademind.intelligence.news.store import NewsStore
from trademind.intelligence.signals.generator import TradeSignalGenerator
from trademind.intelligence.signals.schemas import InstrumentSpec, PortfolioState
from trademind.intelligence.strategy.pipeline import (
    _HTF_DEFAULT_MAP,
    CentralIntelligenceEngine,
)
from trademind.intelligence.strategy.schemas import (
    AccountConstraints,
    AnalysisRequest,
    TradeDecision,
    TradingStyle,
)

logger = get_logger("execution.monitoring.runner")


class StrategyDiagnosticItem(BaseModel):
    strategy: str
    eligible: bool
    fit_score: float
    matched_conditions: list[str] = Field(default_factory=list)
    failed_conditions: list[str] = Field(default_factory=list)


class CycleDiagnostic(BaseModel):
    symbol: str
    market_regime: str
    data_quality: str = "unknown"
    timeframes_analyzed: list[str] = Field(default_factory=list)
    indicators_calculated: dict[str, float] = Field(default_factory=dict)
    strategies_evaluated: list[str] = Field(default_factory=list)
    strategy_results: list[StrategyDiagnosticItem] = Field(default_factory=list)
    news_considered: list[str] = Field(default_factory=list)
    economic_events_considered: list[str] = Field(default_factory=list)
    selected_strategy: str | None = None
    direction: str
    confidence_score: float
    confidence_breakdown: dict[str, float] = Field(default_factory=dict)
    rejection_reasons: list[str] = Field(default_factory=list)
    risk_validation: str = "NOT_EVALUATED"
    execution_status: str = "NOT_SUBMITTED"


class MonitorCycleSummary(BaseModel):
    cycle_at: datetime
    instruments_checked: int = 0
    signals_generated: int = 0
    paper_orders_executed: int = 0
    positions_updated: int = 0
    diagnostics: list[CycleDiagnostic] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class PaperTradingMonitorRunner:
    """Runs scheduled paper-trading cycles using validated real market data."""

    def __init__(
        self,
        *,
        market_adapter: Any,
        settings: Settings,
        paper_engine: PaperTradingEngine | None = None,
        signal_tracker: SignalTracker | None = None,
    ) -> None:
        self._adapter = market_adapter
        self._settings = settings
        self._state_dir = Path(settings.monitoring.state_dir)
        self._paper_path = self._state_dir / "paper_state.json"
        self._tracker_path = self._state_dir / "signal_tracker.json"

        if paper_engine is not None:
            self.paper = paper_engine
        elif self._paper_path.is_file():
            self.paper = PaperTradingEngine.load_state(self._paper_path)
        else:
            self.paper = PaperTradingEngine(
                initial_balance=settings.execution.initial_paper_balance,
                fee_bps_per_side=settings.execution.simulated_fee_bps,
                slippage_bps_per_side=settings.execution.simulated_slippage_bps,
            )

        if signal_tracker is not None:
            self.tracker = signal_tracker
        elif self._tracker_path.is_file():
            self.tracker = SignalTracker.load(self._tracker_path)
        else:
            self.tracker = SignalTracker()

        self._normalizer = MarketDataNormalizer()
        self._pipeline = CentralIntelligenceEngine()
        self._signal_gen = TradeSignalGenerator()
        self._last_candle_ts: dict[str, datetime] = {}
        self._running = False

    def stop(self) -> None:
        """Signal graceful shutdown."""
        self._running = False

    def persist(self) -> None:
        """Save paper account and signal tracker state to disk."""
        self.paper.save_state(self._paper_path)
        self.tracker.save(self._tracker_path)

    def run_once(
        self,
        instruments: list[tuple[str, AssetClass, Timeframe]],
        *,
        limit: int = 60,
        now: datetime | None = None,
        raw_news: list[RawNewsArticle] | None = None,
        calendar_events: list[EconomicEvent] | None = None,
    ) -> MonitorCycleSummary:
        """Execute one deterministic monitoring, analysis, and paper-execution cycle."""
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        summary = MonitorCycleSummary(cycle_at=ref_now)
        provider_name = getattr(self._adapter, "provider_name", "unknown")

        effective_news = raw_news
        if effective_news is None:
            news_store_path = self._state_dir / "news_store.json"
            if news_store_path.is_file():
                stored_news = NewsStore(news_store_path).query(
                    recent_hours=72.0, include_stale=False, now=ref_now
                )
                effective_news = [
                    RawNewsArticle(
                        provider=n.provider,
                        external_id=n.id,
                        headline=n.headline,
                        publisher=n.publisher,
                        url=n.url,
                        published_at=n.published_at,
                        retrieved_at=n.retrieved_at,
                        summary=n.summary,
                        raw_symbols=n.extracted_assets,
                        raw_category=n.category.value,
                        language=n.language,
                        is_delayed=n.is_delayed,
                        timestamp_missing=n.timestamp_missing,
                    )
                    for n in stored_news
                ]

        effective_cal = calendar_events
        if effective_cal is None:
            cal_store_path = self._state_dir / "calendar_store.json"
            if cal_store_path.is_file():
                stored_cal = CalendarStore(cal_store_path).query(recent_hours=24.0, now=ref_now)
                effective_cal = [c.to_economic_event() for c in stored_cal]

        for symbol, asset_class, timeframe in instruments:
            summary.instruments_checked += 1
            try:
                raw_bars = self._adapter.fetch_ohlcv(symbol, timeframe, limit=limit)
                norm = self._normalizer.normalize(
                    raw_bars,
                    asset_class=asset_class,
                    provider=provider_name,
                    now=ref_now,
                    max_age_seconds=float(self._settings.monitoring.max_candle_age_seconds),
                )
                if norm.quality_tier in (
                    DataQualityTier.MISSING,
                    DataQualityTier.INVALID,
                    DataQualityTier.STALE,
                ):
                    summary.errors.append(
                        f"{symbol}: skipped signal due to data quality '{norm.quality_tier.value}'."
                    )
                    continue

                bars = [c.to_ohlcv_bar() for c in norm.candles]
                latest_bar = bars[-1]

                # Update open paper positions & chronological signal tracker
                self.paper.process_market_bar(
                    norm.symbol,
                    high=latest_bar.high,
                    low=latest_bar.low,
                    close=latest_bar.close,
                )
                summary.positions_updated += 1
                self.tracker.evaluate_candles(norm.symbol, bars)

                # Detect newly completed candle
                cache_key = f"{norm.symbol}:{timeframe.value}"
                if self._last_candle_ts.get(cache_key) == latest_bar.timestamp:
                    continue
                self._last_candle_ts[cache_key] = latest_bar.timestamp

                report_rep = self.paper.portfolio_report()
                req = AnalysisRequest(
                    symbol=norm.symbol,
                    market=asset_class,
                    exchange=provider_name,
                    trading_style=TradingStyle.INTRADAY,
                    timeframe=timeframe,
                    account=AccountConstraints(
                        account_equity=report_rep.total_equity,
                        max_risk_per_trade_pct=self._settings.risk.max_risk_per_trade_pct,
                        max_daily_loss_pct=self._settings.risk.max_daily_loss_pct,
                        min_risk_reward_ratio=self._settings.risk.min_risk_reward_ratio,
                    ),
                    analysis_date=ref_now,
                )
                htf_tf = _HTF_DEFAULT_MAP.get(timeframe)
                htf_bars = None
                if htf_tf is not None and htf_tf != timeframe:
                    try:
                        raw_htf = self._adapter.fetch_ohlcv(symbol, htf_tf, limit=limit)
                        norm_htf = self._normalizer.normalize(
                            raw_htf,
                            asset_class=asset_class,
                            provider=provider_name,
                            now=ref_now,
                            max_age_seconds=float(
                                max(self._settings.monitoring.max_candle_age_seconds, 86400)
                            ),
                        )
                        if norm_htf.candles and all(
                            c.timeframe == htf_tf for c in norm_htf.candles
                        ):
                            htf_bars = [c.to_ohlcv_bar() for c in norm_htf.candles]
                    except Exception as htf_exc:
                        logger.debug(
                            "HTF fetch skipped for %s (%s): %s", symbol, htf_tf.value, htf_exc
                        )

                decision = self._pipeline.run(
                    req,
                    ltf_bars=bars,
                    htf_bars=htf_bars,
                    raw_news=effective_news,
                    calendar_events=effective_cal,
                    data_quality=norm.quality_tier.value,
                )
                portfolio = PortfolioState(
                    account_equity=report_rep.total_equity,
                    current_drawdown_pct=report_rep.max_drawdown_pct,
                    open_notional_value=report_rep.exposure_value,
                    open_symbols=[p.symbol for p in report_rep.open_positions],
                )
                spec = InstrumentSpec(symbol=norm.symbol, asset_class=asset_class)
                sig = self._signal_gen.generate_from_decision(
                    decision,
                    spec=spec,
                    portfolio=portfolio,
                    exchange_or_provider=provider_name,
                    atr_value=decision.indicators_calculated.get("atr_14"),
                )
                summary.signals_generated += 1

                executed = False
                risk_status = "NOT_EVALUATED"
                exec_status = "NOT_SUBMITTED"
                is_duplicate = any(
                    rec.symbol == norm.symbol
                    and rec.timeframe == timeframe
                    and rec.direction == sig.direction
                    and rec.outcome.value in ("pending", "open")
                    and rec.expires_at > ref_now
                    for rec in self.tracker.list_records()
                )
                if sig.direction != TradeDecision.NO_TRADE:
                    risk_status = "APPROVED" if sig.position_size > 0 else "REJECTED"
                elif decision.decision != TradeDecision.NO_TRADE:
                    risk_status = "REJECTED"

                if (
                    self._settings.monitoring.paper_execution_enabled
                    and sig.direction != TradeDecision.NO_TRADE
                ):
                    if is_duplicate:
                        exec_status = "DUPLICATE_SIGNAL_BLOCKED"
                    else:
                        core_sig = sig.to_core_signal()
                        if core_sig is not None and sig.position_size > 0:
                            self.paper.execute_signal(core_sig, sig.position_size)
                            summary.paper_orders_executed += 1
                            executed = True
                            exec_status = "EXECUTED_PAPER"
                elif sig.direction != TradeDecision.NO_TRADE:
                    exec_status = "PAPER_EXECUTION_DISABLED"

                strat_names = [ev.strategy.name for ev in decision.strategy_evaluations]
                rej_reasons = (
                    list(sig.invalidation_conditions)
                    if sig.direction == TradeDecision.NO_TRADE
                    else []
                )
                summary.diagnostics.append(
                    CycleDiagnostic(
                        symbol=norm.symbol,
                        market_regime=decision.market_regime.value,
                        data_quality=decision.data_quality,
                        timeframes_analyzed=decision.timeframes_analyzed,
                        indicators_calculated=decision.indicators_calculated,
                        strategies_evaluated=strat_names,
                        strategy_results=[
                            StrategyDiagnosticItem(
                                strategy=ev.strategy.name,
                                eligible=ev.eligible,
                                fit_score=ev.fit_score,
                                matched_conditions=ev.matched_conditions,
                                failed_conditions=ev.failed_conditions,
                            )
                            for ev in decision.strategy_evaluations
                        ],
                        news_considered=decision.news_context,
                        economic_events_considered=decision.economic_event_context,
                        selected_strategy=decision.preferred_strategy,
                        direction=sig.direction.value,
                        confidence_score=sig.confidence_assessment.score,
                        confidence_breakdown=sig.confidence_assessment.quality_factors,
                        rejection_reasons=rej_reasons,
                        risk_validation=risk_status,
                        execution_status=exec_status,
                    )
                )

                self.tracker.record_signal(
                    sig,
                    market_regime=decision.market_regime,
                    executed_as_paper_trade=executed,
                    strategies_evaluated=strat_names,
                    rejection_reasons=rej_reasons,
                    risk_validation=risk_status,
                    execution_status=exec_status,
                )
            except Exception as exc:
                logger.warning("Monitor error for %s: %s", symbol, exc)
                summary.errors.append(f"{symbol}: {exc}")

        self.persist()
        return summary

    def run_loop(
        self,
        instruments: list[tuple[str, AssetClass, Timeframe]],
        *,
        max_cycles: int | None = None,
    ) -> list[MonitorCycleSummary]:
        """Run bounded or continuous polling cycles with graceful shutdown."""
        self._running = True
        summaries: list[MonitorCycleSummary] = []
        cycles = 0
        try:
            while self._running:
                summaries.append(self.run_once(instruments))
                cycles += 1
                if max_cycles is not None and cycles >= max_cycles:
                    break
                time.sleep(self._settings.monitoring.poll_interval_seconds)
        finally:
            self._running = False
            self.persist()
        return summaries
