"""Safe read-only MCP tool implementations for TradeMind AI."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from trademind.core.exceptions import TradeMindError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.execution.tracking.analytics import PerformanceAnalyticsEngine
from trademind.execution.tracking.tracker import SignalTracker
from trademind.intelligence.analysis import TechnicalAnalysisEngine
from trademind.intelligence.calendar import build_economic_calendar_report
from trademind.intelligence.indicators import IndicatorEngine
from trademind.intelligence.market_data.normalizer import (
    DataQualityTier,
    MarketDataNormalizer,
)
from trademind.intelligence.news import NewsProcessor
from trademind.intelligence.signals.generator import TradeSignalGenerator
from trademind.intelligence.signals.schemas import InstrumentSpec, PortfolioState
from trademind.intelligence.skill_router import (
    build_skill_analysis_response,
    validate_tool_symbol,
)
from trademind.intelligence.strategy.pipeline import CentralIntelligenceEngine
from trademind.intelligence.strategy.schemas import (
    AccountConstraints,
    AnalysisRequest,
    TradeDecision,
    TradingStyle,
)


def _parse_timeframe(raw: str) -> Timeframe:
    try:
        return Timeframe(raw.strip().lower())
    except ValueError as exc:
        raise TradeMindError(
            "Invalid timeframe.",
            context={"timeframe": raw, "allowed": [t.value for t in Timeframe]},
        ) from exc


class TradeMindMCPTools:
    """Read-only research tools exposed to MCP-compatible AI agents."""

    def __init__(
        self,
        *,
        market_adapter: Any | None = None,
        news_adapter: Any | None = None,
        calendar_adapter: Any | None = None,
        coingecko_adapter: Any | None = None,
    ) -> None:
        self._market = market_adapter
        self._news = news_adapter
        self._calendar = calendar_adapter
        self._coingecko = coingecko_adapter
        self._indicator_engine = IndicatorEngine()
        self._analysis_engine = TechnicalAnalysisEngine(self._indicator_engine)
        self._news_processor = NewsProcessor()
        self._normalizer = MarketDataNormalizer()
        self._pipeline = CentralIntelligenceEngine(
            analysis_engine=self._analysis_engine,
            news_processor=self._news_processor,
        )
        self._signal_gen = TradeSignalGenerator()

    def get_market_price(self, symbol: str) -> dict[str, Any]:
        """Retrieve latest quote and freshness metadata for a symbol."""
        clean_sym = validate_tool_symbol(symbol)
        if self._market is None or not hasattr(self._market, "fetch_quote"):
            raise TradeMindError("No quote-capable market data adapter configured.")
        quote = self._market.fetch_quote(clean_sym)
        return dict(quote.model_dump(mode="json"))

    def get_historical_candles(
        self, symbol: str, timeframe: str = "1h", limit: int = 100
    ) -> list[dict[str, Any]]:
        """Retrieve normalized OHLCV historical candles."""
        clean_sym = validate_tool_symbol(symbol)
        if not (1 <= limit <= 1000):
            raise TradeMindError("limit must be between 1 and 1000.", context={"limit": limit})
        if self._market is None or not hasattr(self._market, "fetch_ohlcv"):
            raise TradeMindError("No OHLCV-capable market data adapter configured.")
        tf = _parse_timeframe(timeframe)
        bars: list[OHLCVBar] = self._market.fetch_ohlcv(clean_sym, tf, limit=limit)
        return [b.model_dump(mode="json") for b in bars]

    def get_market_overview(self) -> dict[str, Any]:
        """Retrieve crypto global dominance or provider health overview."""
        overview: dict[str, Any] = {"timestamp": datetime.now(tz=UTC).isoformat()}
        if self._coingecko is not None and hasattr(self._coingecko, "fetch_global_dominance"):
            overview["crypto_dominance_pct"] = self._coingecko.fetch_global_dominance()
        if self._market is not None and hasattr(self._market, "health_check"):
            overview["market_provider_health"] = self._market.health_check().model_dump(mode="json")
        if len(overview) == 1:
            raise TradeMindError("No market overview providers configured.")
        return overview

    def search_financial_news(
        self, symbols: list[str] | None = None, limit: int = 10
    ) -> list[dict[str, Any]]:
        """Retrieve and process financial news with source attribution."""
        if self._news is None:
            raise TradeMindError("No financial news adapter configured.")
        if hasattr(self._news, "fetch_news"):
            items = self._news.fetch_news(symbols=symbols, limit=limit)
            return [it.model_dump(mode="json") for it in items]
        raise TradeMindError("Configured news adapter does not implement fetch_news.")

    def get_economic_calendar(self, days_ahead: int = 7) -> dict[str, Any]:
        """Retrieve upcoming and recent economic calendar events."""
        if self._calendar is None:
            raise TradeMindError("No economic calendar adapter configured.")
        now = datetime.now(tz=UTC)
        end = now + timedelta(days=max(1, min(days_ahead, 30)))
        if hasattr(self._calendar, "fetch_details"):
            details = self._calendar.fetch_details(now, end)
            return build_economic_calendar_report(details, now, end).model_dump(mode="json")
        events = self._calendar.fetch_events(now, end)
        return {"events": [e.model_dump(mode="json") for e in events]}

    def get_asset_information(self, symbol: str) -> dict[str, Any]:
        """Retrieve company fundamentals or asset metadata."""
        if self._market is None or not hasattr(self._market, "fetch_fundamentals"):
            raise TradeMindError("Configured market adapter does not support asset fundamentals.")
        return dict(self._market.fetch_fundamentals(symbol).model_dump(mode="json"))

    def calculate_indicators(
        self, symbol: str, timeframe: str = "1h", limit: int = 100
    ) -> dict[str, Any]:
        """Fetch historical candles and compute the 16-indicator suite."""
        if self._market is None or not hasattr(self._market, "fetch_ohlcv"):
            raise TradeMindError("No OHLCV-capable market data adapter configured.")
        tf = _parse_timeframe(timeframe)
        bars = self._market.fetch_ohlcv(symbol, tf, limit=limit)
        return self._indicator_engine.compute(bars).model_dump(mode="json")

    def analyze_market(
        self, symbol: str, timeframe: str = "1h", limit: int = 100
    ) -> dict[str, Any]:
        """Run full causal technical analysis (Price Action, SMC, Volume, Indicators)."""
        clean_sym = validate_tool_symbol(symbol)
        if self._market is None or not hasattr(self._market, "fetch_ohlcv"):
            raise TradeMindError("No OHLCV-capable market data adapter configured.")
        tf = _parse_timeframe(timeframe)
        bars = self._market.fetch_ohlcv(clean_sym, tf, limit=limit)
        report = self._analysis_engine.analyze_report(clean_sym, tf, bars)
        return report.model_dump(mode="json")

    def evaluate_strategies_and_signal(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        limit: int = 100,
        account_equity: float = 100_000.0,
        max_risk_pct: float = 1.0,
        *,
        now: datetime | None = None,
        create_proposal_dir: str | None = None,
    ) -> dict[str, Any]:
        """Run full intelligence, strategy evaluation, risk validation, and 11-section output."""
        clean_sym = validate_tool_symbol(symbol)
        try:
            asset_class = AssetClass(market.strip().lower())
        except ValueError as exc:
            raise TradeMindError("Invalid market category.", context={"market": market}) from exc
        if account_equity <= 0 or not (0 < max_risk_pct <= 10.0):
            raise TradeMindError("Invalid account_equity or max_risk_pct.")
        if self._market is None or not hasattr(self._market, "fetch_ohlcv"):
            raise TradeMindError("No OHLCV-capable market data adapter configured.")

        tf = _parse_timeframe(timeframe)
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        provider_name = getattr(self._market, "provider_name", "unknown")
        raw_bars = self._market.fetch_ohlcv(clean_sym, tf, limit=limit)
        norm = self._normalizer.normalize(
            raw_bars, asset_class=asset_class, provider=provider_name, now=ref_now
        )
        if norm.quality_tier in (DataQualityTier.MISSING, DataQualityTier.INVALID):
            raise TradeMindError(
                "Market data is missing or invalid; cannot generate signal.",
                context={"symbol": clean_sym, "quality": norm.quality_tier.value},
            )
        bars = [c.to_ohlcv_bar() for c in norm.candles]
        req = AnalysisRequest(
            symbol=clean_sym,
            market=asset_class,
            exchange=provider_name,
            trading_style=TradingStyle.INTRADAY,
            timeframe=tf,
            account=AccountConstraints(
                account_equity=account_equity,
                max_risk_per_trade_pct=max_risk_pct,
            ),
            analysis_date=ref_now,
        )
        dec = self._pipeline.run(req, ltf_bars=bars, data_quality=norm.quality_tier.value)
        sig = self._signal_gen.generate_from_decision(
            dec,
            spec=InstrumentSpec(symbol=clean_sym, asset_class=asset_class),
            portfolio=PortfolioState(account_equity=account_equity),
            exchange_or_provider=provider_name,
            atr_value=dec.indicators_calculated.get("atr_14"),
        )
        resp = build_skill_analysis_response(
            decision=dec,
            signal=sig,
            data_freshness=norm.quality_tier.value,
            data_timestamp=bars[-1].timestamp,
        )
        out = resp.model_dump(mode="json")
        if create_proposal_dir and sig.direction != TradeDecision.NO_TRADE:
            from trademind.execution.approval import ApprovalWorkflowStore

            store = ApprovalWorkflowStore(Path(create_proposal_dir) / "signal_approvals.json")
            prop = store.create_proposal(
                sig,
                reference_price=bars[-1].close,
                account_equity=account_equity,
                available_balance=account_equity,
                data_freshness=norm.quality_tier.value,
                now=ref_now,
            )
            out["pending_proposal_id"] = prop.signal_id
            out["approval_prompt"] = (
                f"To execute in paper mode, reply: "
                f"'Approve signal {prop.signal_id} for paper execution.'"
            )
        return out

    def get_paper_portfolio(self, state_dir: str = "data") -> dict[str, Any]:
        """Read-only inspection of current paper positions, equity, and latest signal."""
        base = Path(state_dir)
        paper_path = base / "paper_state.json"
        tracker_path = base / "signal_tracker.json"
        paper = (
            PaperTradingEngine.load_state(paper_path)
            if paper_path.is_file()
            else PaperTradingEngine()
        )
        tracker = SignalTracker.load(tracker_path) if tracker_path.is_file() else SignalTracker()
        records = sorted(tracker.list_records(), key=lambda r: r.generated_at, reverse=True)
        latest = records[0].model_dump(mode="json") if records else None
        return {
            "simulated": True,
            "portfolio": paper.portfolio_report().model_dump(mode="json"),
            "latest_signal": latest,
        }

    def get_performance_summary(self, state_dir: str = "data") -> dict[str, Any]:
        """Read-only forward paper-trading performance analytics."""
        base = Path(state_dir)
        paper_path = base / "paper_state.json"
        tracker_path = base / "signal_tracker.json"
        paper = (
            PaperTradingEngine.load_state(paper_path)
            if paper_path.is_file()
            else PaperTradingEngine()
        )
        tracker = SignalTracker.load(tracker_path) if tracker_path.is_file() else SignalTracker()
        p_rep = paper.portfolio_report()
        perf = PerformanceAnalyticsEngine().analyze_paper_performance(
            signals=tracker.list_records(),
            paper_trades=p_rep.trade_history,
            order_history=p_rep.order_history,
            initial_balance=p_rep.initial_balance,
            max_drawdown_pct=p_rep.max_drawdown_pct,
        )
        return perf.model_dump(mode="json")

    def execute_paper_signal(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        state_dir: str = "data",
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Evaluate and execute ONLY simulated paper trades (never live broker orders)."""
        base = Path(state_dir)
        paper_path = base / "paper_state.json"
        tracker_path = base / "signal_tracker.json"
        paper = (
            PaperTradingEngine.load_state(paper_path)
            if paper_path.is_file()
            else PaperTradingEngine()
        )
        tracker = SignalTracker.load(tracker_path) if tracker_path.is_file() else SignalTracker()
        p_rep = paper.portfolio_report()

        clean_sym = validate_tool_symbol(symbol)
        asset_class = AssetClass(market.strip().lower())
        tf = _parse_timeframe(timeframe)
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        if self._market is None or not hasattr(self._market, "fetch_ohlcv"):
            raise TradeMindError("No OHLCV-capable market data adapter configured.")
        provider_name = getattr(self._market, "provider_name", "unknown")
        raw_bars = self._market.fetch_ohlcv(clean_sym, tf, limit=100)
        norm = self._normalizer.normalize(
            raw_bars, asset_class=asset_class, provider=provider_name, now=ref_now
        )
        bars = [c.to_ohlcv_bar() for c in norm.candles]
        req = AnalysisRequest(
            symbol=clean_sym,
            market=asset_class,
            exchange=provider_name,
            trading_style=TradingStyle.INTRADAY,
            timeframe=tf,
            account=AccountConstraints(account_equity=p_rep.total_equity),
            analysis_date=ref_now,
        )
        dec = self._pipeline.run(req, ltf_bars=bars, data_quality=norm.quality_tier.value)
        sig = self._signal_gen.generate_from_decision(
            dec,
            spec=InstrumentSpec(symbol=clean_sym, asset_class=asset_class),
            portfolio=PortfolioState(
                account_equity=p_rep.total_equity,
                current_drawdown_pct=p_rep.max_drawdown_pct,
                open_notional_value=p_rep.exposure_value,
                open_symbols=[p.symbol for p in p_rep.open_positions],
            ),
            exchange_or_provider=provider_name,
            atr_value=dec.indicators_calculated.get("atr_14"),
        )

        executed = False
        order_result: dict[str, Any] | None = None
        if sig.direction != TradeDecision.NO_TRADE and sig.position_size > 0:
            core_sig = sig.to_core_signal()
            if core_sig is not None:
                res = paper.execute_signal(core_sig, sig.position_size)
                order_result = res.model_dump(mode="json")
                executed = True

        tracker.record_signal(
            sig,
            market_regime=dec.market_regime,
            executed_as_paper_trade=executed,
            strategies_evaluated=[e.strategy.name for e in dec.strategy_evaluations],
            rejection_reasons=list(sig.invalidation_conditions)
            if sig.direction == TradeDecision.NO_TRADE
            else [],
            risk_validation="APPROVED"
            if (sig.direction != TradeDecision.NO_TRADE and sig.position_size > 0)
            else "NOT_EVALUATED",
            execution_status="EXECUTED_PAPER" if executed else "NOT_SUBMITTED",
        )
        paper.save_state(paper_path)
        tracker.save(tracker_path)
        return {
            "simulated": True,
            "executed": executed,
            "signal_direction": sig.direction.value,
            "order_result": order_result,
        }
