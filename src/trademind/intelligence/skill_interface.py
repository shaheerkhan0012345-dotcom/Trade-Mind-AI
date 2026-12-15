"""Stable, standardized Python engine interface for the TradeMind AI skill."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.exceptions import TradeMindError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.core.security import redact_secrets, redact_value
from trademind.execution.backtest import (
    HistoricalBacktestConfig,
    StrategyResearchEngine,
    UnifiedResearchStore,
    UnifiedResearchWorkflow,
)
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.execution.tracking.tracker import SignalTracker
from trademind.intelligence.market_data.resolver import resolve_conversational_request
from trademind.intelligence.market_data.symbols import map_symbol_for_provider
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import InstrumentSpec, PortfolioState
from trademind.intelligence.skill_router import validate_tool_symbol
from trademind.intelligence.strategy.schemas import TradeDecision
from trademind.intelligence.unified_signal import (
    ReproducibilityStore,
    UnifiedIntelligencePipeline,
)
from trademind.mcp.tools import TradeMindMCPTools


class SkillToolResponse(BaseModel):
    """Standardized response envelope for every skill-to-engine tool call."""

    success: bool
    tool_name: str
    requested_instrument: str | None = None
    resolved_instrument: str | None = None
    market_category: str | None = None
    data_timestamp: datetime | None = None
    data_freshness: str = "unavailable"
    result: Any = None
    warnings: list[str] = Field(default_factory=list)
    error: dict[str, Any] | None = None


class SkillEngineInterface:
    """Allowlisted, validated interface connecting AI assistants to TradeMind Python engines."""

    ALLOWED_TOOLS: tuple[str, ...] = (
        "identify_market",
        "resolve_symbol",
        "get_market_data",
        "get_news",
        "get_economic_calendar",
        "run_technical_analysis",
        "evaluate_strategies",
        "calculate_risk",
        "generate_signal",
        "explain_signal",
        "run_unified_analysis",
        "compare_instruments",
        "run_strategy_research",
        "compare_backtest_strategies",
        "get_paper_account",
        "get_positions",
        "get_performance_report",
    )

    def __init__(
        self,
        *,
        tools: TradeMindMCPTools | None = None,
        market_adapter: Any | None = None,
        news_adapter: Any | None = None,
        calendar_adapter: Any | None = None,
        coingecko_adapter: Any | None = None,
        state_dir: str | Path = "data",
    ) -> None:
        self._tools = tools or TradeMindMCPTools(
            market_adapter=market_adapter,
            news_adapter=news_adapter,
            calendar_adapter=calendar_adapter,
            coingecko_adapter=coingecko_adapter,
        )
        self._state_dir = str(state_dir)
        self._risk = RiskManagementEngine()

    def dispatch(self, tool_name: str, **kwargs: Any) -> SkillToolResponse:
        """Invoke an allowlisted tool by name; rejects unknown tools."""
        if tool_name not in self.ALLOWED_TOOLS:
            return SkillToolResponse(
                success=False,
                tool_name=tool_name,
                error={
                    "type": "DisallowedToolError",
                    "message": f"Tool '{tool_name}' is not in the allowlisted skill interface.",
                    "allowed_tools": list(self.ALLOWED_TOOLS),
                },
            )
        fn: Callable[..., SkillToolResponse] = getattr(self, tool_name)
        return fn(**kwargs)

    @staticmethod
    def _error_response(
        tool_name: str,
        exc: Exception,
        *,
        requested: str | None = None,
        resolved: str | None = None,
        market: str | None = None,
    ) -> SkillToolResponse:
        ctx = exc.context if isinstance(exc, TradeMindError) else {}
        return SkillToolResponse(
            success=False,
            tool_name=tool_name,
            requested_instrument=requested,
            resolved_instrument=resolved,
            market_category=market,
            data_freshness="unavailable",
            error={
                "type": type(exc).__name__,
                "message": redact_secrets(str(exc)),
                "context": redact_value(ctx),
            },
        )

    def identify_market(self, query: str) -> SkillToolResponse:
        try:
            res = resolve_conversational_request(query)
            return SkillToolResponse(
                success=True,
                tool_name="identify_market",
                requested_instrument=query,
                resolved_instrument=res.symbol,
                market_category=res.asset_class.value,
                data_timestamp=datetime.now(tz=UTC),
                data_freshness="metadata_only",
                result=res.model_dump(mode="json"),
                warnings=list(res.limitations),
            )
        except Exception as exc:
            return self._error_response("identify_market", exc, requested=query)

    def resolve_symbol(self, symbol: str, market: str, provider: str) -> SkillToolResponse:
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = AssetClass(market.strip().lower())
            mapped = map_symbol_for_provider(clean_sym, asset_class=ac, provider=provider)
            return SkillToolResponse(
                success=True,
                tool_name="resolve_symbol",
                requested_instrument=symbol,
                resolved_instrument=mapped,
                market_category=ac.value,
                data_timestamp=datetime.now(tz=UTC),
                data_freshness="metadata_only",
                result={"provider": provider, "canonical": clean_sym, "provider_symbol": mapped},
            )
        except Exception as exc:
            return self._error_response("resolve_symbol", exc, requested=symbol, market=market)

    def get_market_data(
        self, symbol: str, market: str = "crypto", timeframe: str = "1h", limit: int = 100
    ) -> SkillToolResponse:
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = AssetClass(market.strip().lower())
            candles = self._tools.get_historical_candles(
                clean_sym, timeframe=timeframe, limit=limit
            )
            ts = datetime.fromisoformat(candles[-1]["timestamp"]) if candles else None
            return SkillToolResponse(
                success=True,
                tool_name="get_market_data",
                requested_instrument=symbol,
                resolved_instrument=clean_sym,
                market_category=ac.value,
                data_timestamp=ts,
                data_freshness="retrieved" if candles else "missing",
                result={"timeframe": timeframe, "count": len(candles), "candles": candles},
            )
        except Exception as exc:
            return self._error_response("get_market_data", exc, requested=symbol, market=market)

    def get_news(self, symbols: list[str] | None = None, limit: int = 10) -> SkillToolResponse:
        try:
            items = self._tools.search_financial_news(symbols=symbols, limit=limit)
            ts = datetime.fromisoformat(items[0]["published_at"]) if items else None
            return SkillToolResponse(
                success=True,
                tool_name="get_news",
                requested_instrument=",".join(symbols) if symbols else None,
                data_timestamp=ts,
                data_freshness="retrieved" if items else "missing",
                result={"count": len(items), "items": items},
            )
        except Exception as exc:
            return self._error_response("get_news", exc)

    def get_economic_calendar(self, days_ahead: int = 7) -> SkillToolResponse:
        try:
            cal = self._tools.get_economic_calendar(days_ahead=days_ahead)
            return SkillToolResponse(
                success=True,
                tool_name="get_economic_calendar",
                data_timestamp=datetime.now(tz=UTC),
                data_freshness="retrieved",
                result=cal,
                warnings=list(cal.get("data_limitations", [])),
            )
        except Exception as exc:
            return self._error_response("get_economic_calendar", exc)

    def run_technical_analysis(
        self, symbol: str, market: str = "crypto", timeframe: str = "1h", limit: int = 100
    ) -> SkillToolResponse:
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = AssetClass(market.strip().lower())
            rep = self._tools.analyze_market(clean_sym, timeframe=timeframe, limit=limit)
            return SkillToolResponse(
                success=True,
                tool_name="run_technical_analysis",
                requested_instrument=symbol,
                resolved_instrument=clean_sym,
                market_category=ac.value,
                data_timestamp=datetime.fromisoformat(rep["analyzed_at"]),
                data_freshness="validated",
                result=rep,
                warnings=list(rep.get("data_limitations", [])),
            )
        except Exception as exc:
            return self._error_response(
                "run_technical_analysis", exc, requested=symbol, market=market
            )

    def evaluate_strategies(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        limit: int = 100,
        *,
        now: datetime | None = None,
    ) -> SkillToolResponse:
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = AssetClass(market.strip().lower())
            res = self._tools.evaluate_strategies_and_signal(
                clean_sym, market=ac.value, timeframe=timeframe, limit=limit, now=now
            )
            return SkillToolResponse(
                success=True,
                tool_name="evaluate_strategies",
                requested_instrument=symbol,
                resolved_instrument=clean_sym,
                market_category=ac.value,
                data_timestamp=datetime.fromisoformat(
                    res["data_timestamp_and_freshness"]["timestamp_utc"]
                ),
                data_freshness=res["data_timestamp_and_freshness"]["freshness"],
                result=res["strategy_evaluations"],
                warnings=list(res["reasons_and_limitations"]),
            )
        except Exception as exc:
            return self._error_response("evaluate_strategies", exc, requested=symbol, market=market)

    def calculate_risk(
        self,
        *,
        symbol: str,
        market: str = "crypto",
        direction: str,
        entry_price: float,
        stop_loss: float,
        account_equity: float = 100_000.0,
    ) -> SkillToolResponse:
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = AssetClass(market.strip().lower())
            td = TradeDecision(direction.strip().upper())
            sizing = self._risk.calculate_position_size(
                direction=td,
                entry_price=entry_price,
                stop_loss=stop_loss,
                spec=InstrumentSpec(symbol=clean_sym, asset_class=ac),
                portfolio=PortfolioState(account_equity=account_equity),
            )
            return SkillToolResponse(
                success=True,
                tool_name="calculate_risk",
                requested_instrument=symbol,
                resolved_instrument=clean_sym,
                market_category=ac.value,
                data_timestamp=datetime.now(tz=UTC),
                data_freshness="calculated",
                result=sizing.model_dump(mode="json"),
                warnings=list(sizing.warnings),
            )
        except Exception as exc:
            return self._error_response("calculate_risk", exc, requested=symbol, market=market)

    def generate_signal(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        limit: int = 100,
        account_equity: float = 100_000.0,
        max_risk_pct: float = 1.0,
        *,
        now: datetime | None = None,
    ) -> SkillToolResponse:
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = AssetClass(market.strip().lower())
            _ = Timeframe(timeframe.strip().lower())
            res = self._tools.evaluate_strategies_and_signal(
                clean_sym,
                market=ac.value,
                timeframe=timeframe,
                limit=limit,
                account_equity=account_equity,
                max_risk_pct=max_risk_pct,
                now=now,
            )
            return SkillToolResponse(
                success=True,
                tool_name="generate_signal",
                requested_instrument=symbol,
                resolved_instrument=clean_sym,
                market_category=ac.value,
                data_timestamp=datetime.fromisoformat(
                    res["data_timestamp_and_freshness"]["timestamp_utc"]
                ),
                data_freshness=res["data_timestamp_and_freshness"]["freshness"],
                result=res,
                warnings=list(res["reasons_and_limitations"]),
            )
        except Exception as exc:
            return self._error_response("generate_signal", exc, requested=symbol, market=market)

    def explain_signal(self, signal_id: str | None = None) -> SkillToolResponse:
        try:
            tracker_path = Path(self._state_dir) / "signal_tracker.json"
            tracker = (
                SignalTracker.load(tracker_path) if tracker_path.is_file() else SignalTracker()
            )
            records = sorted(tracker.list_records(), key=lambda r: r.generated_at, reverse=True)
            target = (
                next((r for r in records if r.signal_id == signal_id), None)
                if signal_id
                else (records[0] if records else None)
            )
            if target is None:
                return SkillToolResponse(
                    success=False,
                    tool_name="explain_signal",
                    error={"type": "NotFoundError", "message": "No matching signal record found."},
                )
            return SkillToolResponse(
                success=True,
                tool_name="explain_signal",
                requested_instrument=target.symbol,
                resolved_instrument=target.symbol,
                market_category=target.asset_class.value,
                data_timestamp=target.generated_at,
                data_freshness="persisted_record",
                result=target.model_dump(mode="json"),
            )
        except Exception as exc:
            return self._error_response("explain_signal", exc)

    def get_paper_account(self) -> SkillToolResponse:
        try:
            port = self._tools.get_paper_portfolio(state_dir=self._state_dir)
            return SkillToolResponse(
                success=True,
                tool_name="get_paper_account",
                data_timestamp=datetime.now(tz=UTC),
                data_freshness="persisted_state",
                result=port["portfolio"],
            )
        except Exception as exc:
            return self._error_response("get_paper_account", exc)

    def get_positions(self) -> SkillToolResponse:
        try:
            paper_path = Path(self._state_dir) / "paper_state.json"
            paper = (
                PaperTradingEngine.load_state(paper_path)
                if paper_path.is_file()
                else PaperTradingEngine()
            )
            positions = [p.model_dump(mode="json") for p in paper.list_positions()]
            return SkillToolResponse(
                success=True,
                tool_name="get_positions",
                data_timestamp=datetime.now(tz=UTC),
                data_freshness="persisted_state",
                result={"count": len(positions), "positions": positions},
            )
        except Exception as exc:
            return self._error_response("get_positions", exc)

    def get_performance_report(self) -> SkillToolResponse:
        try:
            perf = self._tools.get_performance_summary(state_dir=self._state_dir)
            return SkillToolResponse(
                success=True,
                tool_name="get_performance_report",
                data_timestamp=datetime.now(tz=UTC),
                data_freshness="persisted_state",
                result=perf,
                warnings=list(perf.get("statistical_caveats", [])),
            )
        except Exception as exc:
            return self._error_response("get_performance_report", exc)

    def run_unified_analysis(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        *,
        bars: list[OHLCVBar] | None = None,
        limit: int = 120,
        as_of: datetime | None = None,
        persist_snapshot: bool = True,
    ) -> SkillToolResponse:
        """Run the Phase 18.6 unified intelligence pipeline for a single instrument."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            asset_class = AssetClass(market.lower())
            tf = Timeframe(timeframe.lower())
            used_bars = bars
            provider = "supplied_fixture"
            if used_bars is None:
                if self._tools._market is None:
                    raise RuntimeError("No market adapter configured and no bars supplied.")
                provider = getattr(self._tools._market, "provider_name", "market_adapter")
                used_bars = self._tools._market.fetch_ohlcv(clean_sym, tf, limit=limit)

            store = ReproducibilityStore(Path(self._state_dir) / "reproducibility")
            pipeline = UnifiedIntelligencePipeline(reproducibility_store=store)
            report = pipeline.run(
                clean_sym,
                asset_class,
                tf,
                used_bars,
                provider=provider,
                as_of=as_of,
                persist_snapshot=persist_snapshot,
            )
            return SkillToolResponse(
                success=True,
                tool_name="run_unified_analysis",
                requested_instrument=symbol,
                resolved_instrument=clean_sym,
                market_category=asset_class.value,
                data_timestamp=report.analysis_timestamp,
                data_freshness="verified" if not report.data_quality_warnings else "degraded",
                result=report.model_dump(mode="json", exclude={"snapshot"}),
                warnings=list(report.data_quality_warnings),
            )
        except Exception as exc:
            return self._error_response("run_unified_analysis", exc, requested=symbol)

    def compare_instruments(
        self,
        instruments: list[dict[str, Any]],
        *,
        as_of: datetime | None = None,
    ) -> SkillToolResponse:
        """Compare multiple instruments using the unified Phase 18.6 pipeline."""
        try:
            pipeline = UnifiedIntelligencePipeline()
            comparisons: list[dict[str, Any]] = []
            for item in instruments:
                sym = validate_tool_symbol(str(item["symbol"]))
                ac = AssetClass(str(item.get("market", "crypto")).lower())
                tf = Timeframe(str(item.get("timeframe", "1h")).lower())
                bars = item.get("bars")
                if bars is None:
                    if self._tools._market is None:
                        raise RuntimeError("No market adapter configured and no bars supplied.")
                    bars = self._tools._market.fetch_ohlcv(sym, tf, limit=120)
                rep = pipeline.run(sym, ac, tf, bars, as_of=as_of, persist_snapshot=False)
                comparisons.append(
                    {
                        "symbol": rep.instrument,
                        "market": rep.market.value,
                        "timeframe": rep.timeframe.value,
                        "direction": rep.direction,
                        "market_regime": rep.market_regime,
                        "trend_direction": rep.trend_direction,
                        "confluence_score": rep.confluence_score,
                        "selected_strategy": rep.selected_strategy,
                        "no_trade_reasons": rep.explanation.no_trade_reasons,
                    }
                )
            return SkillToolResponse(
                success=True,
                tool_name="compare_instruments",
                data_timestamp=as_of or datetime.now(tz=UTC),
                data_freshness="verified",
                result={"count": len(comparisons), "comparisons": comparisons},
            )
        except Exception as exc:
            return self._error_response("compare_instruments", exc)

    def run_strategy_research(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        strategy_id: str = "trend_following",
        *,
        bars: list[OHLCVBar] | None = None,
        limit: int = 200,
        initial_capital: float = 100_000.0,
        persist: bool = True,
    ) -> SkillToolResponse:
        """Run the Phase 19 unified historical backtest, walk-forward, and qualification flow."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = AssetClass(market.lower())
            tf = Timeframe(timeframe.lower())
            used_bars = bars
            if used_bars is None:
                if self._tools._market is None:
                    raise RuntimeError("No market adapter configured and no bars supplied.")
                used_bars = self._tools._market.fetch_ohlcv(clean_sym, tf, limit=limit)

            cfg = HistoricalBacktestConfig(
                initial_capital=initial_capital,
                symbol=clean_sym,
                asset_class=ac,
                timeframe=tf,
                strategy_id=strategy_id,
                min_warmup_bars=min(50, max(10, len(used_bars) // 4)),
            )
            store = UnifiedResearchStore(Path(self._state_dir) / "research")
            wf = UnifiedResearchWorkflow(store=store)
            report = wf.run(raw_records=used_bars, config=cfg, persist=persist)
            return SkillToolResponse(
                success=True,
                tool_name="run_strategy_research",
                requested_instrument=symbol,
                resolved_instrument=clean_sym,
                market_category=ac.value,
                data_timestamp=report.created_at,
                data_freshness="verified" if not report.limitations else "with_limitations",
                result=report.model_dump(mode="json"),
                warnings=list(report.limitations),
            )
        except Exception as exc:
            return self._error_response("run_strategy_research", exc, requested=symbol)

    def compare_backtest_strategies(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        strategy_ids: list[str] | None = None,
        *,
        bars: list[OHLCVBar] | None = None,
        limit: int = 200,
    ) -> SkillToolResponse:
        """Compare multiple strategies on historical data using robustness metrics."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = AssetClass(market.lower())
            tf = Timeframe(timeframe.lower())
            used_bars = bars
            if used_bars is None:
                if self._tools._market is None:
                    raise RuntimeError("No market adapter configured and no bars supplied.")
                used_bars = self._tools._market.fetch_ohlcv(clean_sym, tf, limit=limit)

            sids = strategy_ids or ["trend_following", "momentum_continuation"]
            candidates = [
                (
                    sid,
                    HistoricalBacktestConfig(
                        symbol=clean_sym,
                        asset_class=ac,
                        timeframe=tf,
                        strategy_id=sid,
                        min_warmup_bars=min(50, max(10, len(used_bars) // 4)),
                    ),
                    None,
                )
                for sid in sids
            ]
            engine = StrategyResearchEngine()
            entries = engine.compare_strategies(
                oos_bars=used_bars, candidates=candidates, min_trades=1
            )
            return SkillToolResponse(
                success=True,
                tool_name="compare_backtest_strategies",
                requested_instrument=symbol,
                resolved_instrument=clean_sym,
                market_category=ac.value,
                data_timestamp=datetime.now(tz=UTC),
                data_freshness="verified",
                result={
                    "count": len(entries),
                    "comparisons": [e.model_dump(mode="json") for e in entries],
                },
            )
        except Exception as exc:
            return self._error_response("compare_backtest_strategies", exc, requested=symbol)
