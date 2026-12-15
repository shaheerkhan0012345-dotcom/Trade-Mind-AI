"""Validated, timeout-bounded tool interface for AI assistant & MCP integrations."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, Field

from trademind.core.exceptions import (
    CalendarIntegrationError,
    ConfigurationError,
    MarketDataError,
    NewsIntegrationError,
    TradeMindError,
)
from trademind.core.logging import get_logger
from trademind.core.models import AssetClass, Timeframe
from trademind.core.runtime import check_runtime_health
from trademind.execution.approval import ApprovalWorkflowStore
from trademind.execution.backtest.historical import BacktestStore
from trademind.execution.gate import ExecutionGate
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.execution.tracking.analytics import PerformanceAnalyticsEngine
from trademind.execution.tracking.tracker import SignalTracker
from trademind.intelligence.market_data.markets import detect_market_session
from trademind.intelligence.market_data.normalizer import DataQualityTier, MarketDataNormalizer
from trademind.intelligence.market_data.resolver import resolve_conversational_request
from trademind.intelligence.market_data.symbols import map_symbol_for_provider
from trademind.intelligence.news.analyzer import NewsBriefingGenerator
from trademind.intelligence.news.processor import NewsProcessor
from trademind.intelligence.signals.risk import RiskManagementEngine
from trademind.intelligence.signals.schemas import InstrumentSpec, PortfolioState
from trademind.intelligence.skill_router import validate_tool_symbol
from trademind.intelligence.strategy.schemas import TradeDecision
from trademind.mcp.tools import TradeMindMCPTools

logger = get_logger("trademind.mcp.interface")

_T = TypeVar("_T")

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
_INJECTION_RE = re.compile(r"(;|&&|\|\||`|\$\(|<script|__import__|eval\(|exec\()", re.IGNORECASE)
_ALLOWED_DIRECTIONS = frozenset({"LONG", "SHORT", "BUY", "SELL"})


class ToolResponse(BaseModel):
    """Standardized Phase 15.3 structured response envelope."""

    success: bool
    market: str | None = None
    instrument: str | None = None
    timeframe: str | None = None
    data_timestamp: str | None = None
    data_status: str = "unavailable"
    result: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)


def _reject_unsafe_text(value: str, field_name: str, *, max_len: int = 200) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len:
        raise TradeMindError(
            f"Invalid {field_name}: must be 1..{max_len} characters.",
            context={"field": field_name},
        )
    if _INJECTION_RE.search(cleaned):
        raise TradeMindError(
            f"Rejected potentially unsafe characters in {field_name}.",
            context={"field": field_name},
        )
    return cleaned


def _parse_market(market: str) -> AssetClass:
    cleaned = _reject_unsafe_text(market, "market", max_len=32).lower()
    try:
        return AssetClass(cleaned)
    except ValueError as exc:
        raise TradeMindError(
            "Invalid market category.",
            context={"market": market, "allowed": [m.value for m in AssetClass]},
        ) from exc


def _parse_timeframe(timeframe: str) -> Timeframe:
    cleaned = _reject_unsafe_text(timeframe, "timeframe", max_len=16).lower()
    try:
        return Timeframe(cleaned)
    except ValueError as exc:
        raise TradeMindError(
            "Invalid timeframe.",
            context={"timeframe": timeframe, "allowed": [t.value for t in Timeframe]},
        ) from exc


def _parse_iso_datetime(raw: str | None, field_name: str) -> datetime | None:
    if raw is None:
        return None
    cleaned = _reject_unsafe_text(raw, field_name, max_len=64)
    try:
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError as exc:
        raise TradeMindError(
            f"Invalid ISO-8601 date for {field_name}.",
            context={"field": field_name, "value": raw},
        ) from exc
    return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)


def _validate_date_range(
    start_date: str | None, end_date: str | None
) -> tuple[datetime | None, datetime | None]:
    start_dt = _parse_iso_datetime(start_date, "start_date")
    end_dt = _parse_iso_datetime(end_date, "end_date")
    if start_dt and end_dt and start_dt >= end_dt:
        raise TradeMindError(
            "Invalid date range: start_date must be earlier than end_date.",
            context={"start_date": start_date, "end_date": end_date},
        )
    return start_dt, end_dt


class TradeMindToolInterface:
    """Validated, timeout-bounded, read/paper-only tool interface for TradeMind AI."""

    EXPOSED_TOOLS: tuple[str, ...] = (
        # Market Data
        "resolve_instrument",
        "get_market_data",
        "get_historical_candles",
        "get_market_status",
        # News
        "get_market_news",
        "get_economic_events",
        "analyze_news_context",
        # Analysis
        "analyze_market",
        "calculate_indicators",
        "analyze_market_structure",
        "evaluate_strategies",
        "calculate_risk",
        # Signals
        "generate_signal",
        "explain_signal",
        "get_signal_history",
        # Paper Trading
        "get_paper_account",
        "get_open_positions",
        "get_order_history",
        "get_performance_report",
        # Manual Approval Workflow
        "list_pending_signals",
        "get_signal_details",
        "approve_signal",
        "reject_signal",
        "cancel_signal",
        "get_approval_history",
        # Runtime, Paper Execution Gate & Backtests
        "get_runtime_health",
        "submit_approved_paper_order",
        "get_backtest_results",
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
        timeout_seconds: float = 15.0,
        max_retries: int = 1,
        max_output_bytes: int = 128_000,
    ) -> None:
        self._tools = tools or TradeMindMCPTools(
            market_adapter=market_adapter,
            news_adapter=news_adapter,
            calendar_adapter=calendar_adapter,
            coingecko_adapter=coingecko_adapter,
        )
        self._state_dir = Path(state_dir)
        self._timeout_seconds = max(0.5, float(timeout_seconds))
        self._max_retries = max(0, min(int(max_retries), 3))
        self._max_output_bytes = max(4096, int(max_output_bytes))
        self._normalizer = MarketDataNormalizer()
        self._news_processor = NewsProcessor()
        self._briefing_gen = NewsBriefingGenerator()
        self._risk = RiskManagementEngine()

    def close(self) -> None:
        """Close any underlying provider HTTP clients safely."""
        for attr in ("_market", "_news", "_calendar", "_coingecko"):
            adapter = getattr(self._tools, attr, None)
            if adapter is not None and hasattr(adapter, "close"):
                try:
                    adapter.close()
                except Exception as exc:  # pragma: no cover - defensive cleanup
                    logger.warning("Adapter close warning for %s: %s", attr, exc)

    def _run_with_reliability(self, operation: str, fn: Callable[[], _T]) -> _T:
        """Execute operation with timeout and controlled retry on transient errors."""
        attempts = 1 + self._max_retries
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    fut = pool.submit(fn)
                    return fut.result(timeout=self._timeout_seconds)
            except FuturesTimeoutError as exc:
                last_exc = TradeMindError(
                    f"Tool '{operation}' timed out after {self._timeout_seconds:.1f}s.",
                    context={"operation": operation, "timeout_seconds": self._timeout_seconds},
                )
                logger.warning(
                    "Timeout in %s (attempt %d/%d): %s", operation, attempt, attempts, exc
                )
            except (MarketDataError, NewsIntegrationError, CalendarIntegrationError) as exc:
                last_exc = exc
                logger.warning(
                    "Transient provider failure in %s (attempt %d/%d): %s",
                    operation,
                    attempt,
                    attempts,
                    exc,
                )
            except TradeMindError:
                raise
        assert last_exc is not None
        raise last_exc

    def _apply_output_limit(self, payload: dict[str, Any], warnings: list[str]) -> dict[str, Any]:
        """Cap oversized list fields inside result so responses stay within max_output_bytes."""
        encoded = json.dumps(payload, default=str)
        if len(encoded.encode("utf-8")) <= self._max_output_bytes:
            return payload
        trimmed = dict(payload)
        for key in ("candles", "items", "events", "records", "orders", "positions"):
            val = trimmed.get(key)
            if isinstance(val, list) and len(val) > 10:
                trimmed[key] = val[-10:] if key == "candles" else val[:10]
                trimmed[f"{key}_truncated"] = True
                warnings.append(
                    f"Output field '{key}' truncated to 10 entries to respect "
                    f"{self._max_output_bytes}-byte limit."
                )
        return trimmed

    def _ok(
        self,
        *,
        market: str | None = None,
        instrument: str | None = None,
        timeframe: str | None = None,
        data_timestamp: str | None = None,
        data_status: str = "validated",
        result: dict[str, Any] | None = None,
        warnings: list[str] | None = None,
    ) -> dict[str, Any]:
        warn_list = list(warnings or [])
        bounded = self._apply_output_limit(result or {}, warn_list)
        return ToolResponse(
            success=True,
            market=market,
            instrument=instrument,
            timeframe=timeframe,
            data_timestamp=data_timestamp or datetime.now(tz=UTC).isoformat(),
            data_status=data_status,
            result=bounded,
            warnings=warn_list,
            errors=[],
        ).model_dump(mode="json")

    def _err(
        self,
        operation: str,
        exc: Exception,
        *,
        market: str | None = None,
        instrument: str | None = None,
        timeframe: str | None = None,
    ) -> dict[str, Any]:
        logger.warning("Tool '%s' failed: %s: %s", operation, type(exc).__name__, exc)
        ctx = exc.context if isinstance(exc, TradeMindError) else {}
        return ToolResponse(
            success=False,
            market=market,
            instrument=instrument,
            timeframe=timeframe,
            data_timestamp=None,
            data_status="error",
            result={},
            warnings=[],
            errors=[
                {
                    "type": type(exc).__name__,
                    "message": str(exc),
                    "context": ctx,
                }
            ],
        ).model_dump(mode="json")

    # ------------------------------------------------------------------
    # MARKET DATA TOOLS
    # ------------------------------------------------------------------
    def resolve_instrument(
        self,
        query: str,
        market: str | None = None,
        provider: str | None = None,
    ) -> dict[str, Any]:
        """Resolve a user query or symbol into canonical instrument, market, and provider symbol."""
        try:
            clean_q = _reject_unsafe_text(query, "query", max_len=120)
            resolved = resolve_conversational_request(clean_q)
            ac = _parse_market(market) if market else resolved.asset_class
            provider_sym = None
            if provider:
                clean_prov = _reject_unsafe_text(provider, "provider", max_len=40).lower()
                provider_sym = map_symbol_for_provider(
                    resolved.symbol, asset_class=ac, provider=clean_prov
                )
            data = resolved.model_dump(mode="json")
            data["provider_symbol"] = provider_sym
            return self._ok(
                market=ac.value,
                instrument=resolved.symbol,
                data_status="metadata_only",
                result=data,
                warnings=list(resolved.limitations),
            )
        except Exception as exc:
            return self._err("resolve_instrument", exc, market=market, instrument=query)

    def get_market_data(self, symbol: str, market: str = "crypto") -> dict[str, Any]:
        """Retrieve latest quote and freshness status for an instrument."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = _parse_market(market)
            quote = self._run_with_reliability(
                "get_market_data", lambda: self._tools.get_market_price(clean_sym)
            )
            ts = str(
                quote.get("timestamp")
                or quote.get("attribution", {}).get("data_timestamp")
                or datetime.now(tz=UTC).isoformat()
            )
            freshness = str(quote.get("attribution", {}).get("freshness", "retrieved"))
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                data_timestamp=ts,
                data_status=freshness,
                result=quote,
            )
        except Exception as exc:
            return self._err("get_market_data", exc, market=market, instrument=symbol)

    def get_historical_candles(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        limit: int = 100,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve and validate historical OHLCV candles with optional UTC date filtering."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = _parse_market(market)
            tf = _parse_timeframe(timeframe)
            if not (1 <= limit <= 1000):
                raise TradeMindError("limit must be between 1 and 1000.", context={"limit": limit})
            start_dt, end_dt = _validate_date_range(start_date, end_date)
            market_adapter = self._tools._market
            if market_adapter is None or not hasattr(market_adapter, "fetch_ohlcv"):
                raise ConfigurationError("No OHLCV-capable market data adapter configured.")

            raw_bars = self._run_with_reliability(
                "get_historical_candles",
                lambda: market_adapter.fetch_ohlcv(clean_sym, tf, limit=limit),
            )
            if start_dt or end_dt:
                raw_bars = [
                    b
                    for b in raw_bars
                    if (start_dt is None or b.timestamp >= start_dt)
                    and (end_dt is None or b.timestamp <= end_dt)
                ]
            provider_name = getattr(market_adapter, "provider_name", "unknown")
            norm = self._normalizer.normalize(
                raw_bars, asset_class=ac, provider=provider_name, now=datetime.now(tz=UTC)
            )
            if norm.quality_tier in (DataQualityTier.MISSING, DataQualityTier.INVALID):
                raise MarketDataError(
                    "Retrieved market data is missing or invalid.",
                    context={"symbol": clean_sym, "quality": norm.quality_tier.value},
                )
            candles = [c.model_dump(mode="json") for c in norm.candles]
            ts = candles[-1]["timestamp"] if candles else None
            warnings = list(norm.issues)
            if norm.quality_tier == DataQualityTier.STALE:
                warnings.append("Market data is marked STALE; treat with caution.")
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                timeframe=tf.value,
                data_timestamp=ts,
                data_status="stale" if norm.quality_tier == DataQualityTier.STALE else "validated",
                result={
                    "provider": provider_name,
                    "quality_tier": norm.quality_tier.value,
                    "count": len(candles),
                    "candles": candles,
                },
                warnings=warnings,
            )
        except Exception as exc:
            return self._err(
                "get_historical_candles",
                exc,
                market=market,
                instrument=symbol,
                timeframe=timeframe,
            )

    def get_market_status(
        self, symbol: str | None = None, market: str = "crypto"
    ) -> dict[str, Any]:
        """Check market trading session status and configured market provider health."""
        try:
            clean_sym = validate_tool_symbol(symbol) if symbol else None
            ac = _parse_market(market)
            now = datetime.now(tz=UTC)
            session = detect_market_session(ac, now)
            open_now = session not in ("weekend_closed", "after_hours_or_closed")
            health = None
            market_adapter = self._tools._market
            if market_adapter is not None and hasattr(market_adapter, "health_check"):
                health = self._run_with_reliability(
                    "get_market_status",
                    lambda: market_adapter.health_check().model_dump(mode="json"),
                )
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                data_timestamp=now.isoformat(),
                data_status="validated" if health else "metadata_only",
                result={
                    "market_open": open_now,
                    "session": session,
                    "checked_at_utc": now.isoformat(),
                    "provider_health": health,
                },
            )
        except Exception as exc:
            return self._err("get_market_status", exc, market=market, instrument=symbol)

    # ------------------------------------------------------------------
    # NEWS & CALENDAR TOOLS
    # ------------------------------------------------------------------
    def get_market_news(
        self,
        symbols: list[str] | None = None,
        market: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Retrieve financial news articles with source attribution."""
        try:
            if not (1 <= limit <= 100):
                raise TradeMindError("limit must be between 1 and 100.", context={"limit": limit})
            clean_syms = [validate_tool_symbol(s) for s in symbols] if symbols else None
            ac = _parse_market(market) if market else None
            items = self._run_with_reliability(
                "get_market_news",
                lambda: self._tools.search_financial_news(symbols=clean_syms, limit=limit),
            )
            ts = str(items[0]["published_at"]) if items else datetime.now(tz=UTC).isoformat()
            return self._ok(
                market=ac.value if ac else None,
                instrument=",".join(clean_syms) if clean_syms else None,
                data_timestamp=ts,
                data_status="retrieved" if items else "unavailable",
                result={"count": len(items), "items": items},
            )
        except Exception as exc:
            return self._err(
                "get_market_news",
                exc,
                market=market,
                instrument=",".join(symbols) if symbols else None,
            )

    def get_economic_events(
        self,
        days_ahead: int = 7,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve upcoming and recent economic calendar events."""
        try:
            if not (1 <= days_ahead <= 30):
                raise TradeMindError(
                    "days_ahead must be between 1 and 30.", context={"days_ahead": days_ahead}
                )
            start_dt, end_dt = _validate_date_range(start_date, end_date)
            cal = self._run_with_reliability(
                "get_economic_events",
                lambda: self._tools.get_economic_calendar(days_ahead=days_ahead),
            )
            if (start_dt or end_dt) and isinstance(cal.get("events"), list):
                filtered = []
                for ev in cal["events"]:
                    raw_ts = (
                        ev.get("scheduled_at_utc") or ev.get("scheduled_at") or ev.get("timestamp")
                    )
                    if raw_ts:
                        ev_dt = _parse_iso_datetime(str(raw_ts), "event_timestamp")
                        if ev_dt and (
                            (start_dt and ev_dt < start_dt) or (end_dt and ev_dt > end_dt)
                        ):
                            continue
                    filtered.append(ev)
                cal = {**cal, "events": filtered}
            return self._ok(
                market="macro",
                data_timestamp=datetime.now(tz=UTC).isoformat(),
                data_status="retrieved",
                result=cal,
                warnings=list(cal.get("data_limitations", [])),
            )
        except Exception as exc:
            return self._err("get_economic_events", exc, market="macro")

    def analyze_news_context(
        self,
        symbol: str,
        market: str = "crypto",
        limit: int = 10,
    ) -> dict[str, Any]:
        """Analyze retrieved news items for sentiment, credibility, and catalyst implications."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = _parse_market(market)
            if not (1 <= limit <= 50):
                raise TradeMindError("limit must be between 1 and 50.", context={"limit": limit})
            news_adapter = self._tools._news
            if news_adapter is None or not hasattr(news_adapter, "fetch_news"):
                raise ConfigurationError("No financial news adapter configured.")

            raw_items = self._run_with_reliability(
                "analyze_news_context",
                lambda: news_adapter.fetch_news(symbols=[clean_sym], limit=limit),
            )
            now = datetime.now(tz=UTC)
            processed = self._news_processor.process(
                raw_items, now=now, target_symbol=clean_sym, target_asset_class=ac
            )
            briefing = self._briefing_gen.asset_news_report(clean_sym, processed, now=now)
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                data_timestamp=now.isoformat(),
                data_status="validated" if processed else "unavailable",
                result=briefing.model_dump(mode="json"),
                warnings=list(briefing.data_limitations),
            )
        except Exception as exc:
            return self._err("analyze_news_context", exc, market=market, instrument=symbol)

    # ------------------------------------------------------------------
    # ANALYSIS TOOLS
    # ------------------------------------------------------------------
    def analyze_market(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        limit: int = 100,
    ) -> dict[str, Any]:
        """Run full causal technical analysis (Price Action, SMC, Volume, Indicators)."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = _parse_market(market)
            tf = _parse_timeframe(timeframe)
            if not (1 <= limit <= 1000):
                raise TradeMindError("limit must be between 1 and 1000.", context={"limit": limit})
            rep = self._run_with_reliability(
                "analyze_market",
                lambda: self._tools.analyze_market(clean_sym, timeframe=tf.value, limit=limit),
            )
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                timeframe=tf.value,
                data_timestamp=str(rep.get("analyzed_at")),
                data_status="validated",
                result=rep,
                warnings=list(rep.get("data_limitations", [])),
            )
        except Exception as exc:
            return self._err(
                "analyze_market", exc, market=market, instrument=symbol, timeframe=timeframe
            )

    def calculate_indicators(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        limit: int = 100,
    ) -> dict[str, Any]:
        """Calculate the 16-indicator technical suite on validated historical candles."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = _parse_market(market)
            tf = _parse_timeframe(timeframe)
            if not (1 <= limit <= 1000):
                raise TradeMindError("limit must be between 1 and 1000.", context={"limit": limit})
            ind = self._run_with_reliability(
                "calculate_indicators",
                lambda: self._tools.calculate_indicators(
                    clean_sym, timeframe=tf.value, limit=limit
                ),
            )
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                timeframe=tf.value,
                data_timestamp=str(ind.get("timestamp")),
                data_status="calculated",
                result=ind,
            )
        except Exception as exc:
            return self._err(
                "calculate_indicators", exc, market=market, instrument=symbol, timeframe=timeframe
            )

    def analyze_market_structure(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        limit: int = 100,
    ) -> dict[str, Any]:
        """Extract Price Action & Smart Money Concepts (BOS, CHoCH, S/R, FVG, Order Blocks)."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = _parse_market(market)
            tf = _parse_timeframe(timeframe)
            if not (1 <= limit <= 1000):
                raise TradeMindError("limit must be between 1 and 1000.", context={"limit": limit})
            rep = self._run_with_reliability(
                "analyze_market_structure",
                lambda: self._tools.analyze_market(clean_sym, timeframe=tf.value, limit=limit),
            )
            structure = {
                "trend_regime": rep.get("trend"),
                "market_structure": rep.get("market_structure"),
                "smc": rep.get("smc"),
                "support_resistance": rep.get("support_resistance", {}),
                "bullish_evidence": rep.get("bullish_evidence", []),
                "bearish_evidence": rep.get("bearish_evidence", []),
            }
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                timeframe=tf.value,
                data_timestamp=str(rep.get("analyzed_at")),
                data_status="validated",
                result=structure,
                warnings=list(rep.get("data_limitations", [])),
            )
        except Exception as exc:
            return self._err(
                "analyze_market_structure",
                exc,
                market=market,
                instrument=symbol,
                timeframe=timeframe,
            )

    def evaluate_strategies(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        limit: int = 100,
        account_equity: float = 100_000.0,
        max_risk_pct: float = 1.0,
    ) -> dict[str, Any]:
        """Evaluate all registered strategies against current market regime and indicators."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = _parse_market(market)
            tf = _parse_timeframe(timeframe)
            if not (1 <= limit <= 1000):
                raise TradeMindError("limit must be between 1 and 1000.", context={"limit": limit})
            if account_equity <= 0 or not (0 < max_risk_pct <= 10.0):
                raise TradeMindError("Invalid account_equity or max_risk_pct.")
            res = self._run_with_reliability(
                "evaluate_strategies",
                lambda: self._tools.evaluate_strategies_and_signal(
                    clean_sym,
                    market=ac.value,
                    timeframe=tf.value,
                    limit=limit,
                    account_equity=account_equity,
                    max_risk_pct=max_risk_pct,
                ),
            )
            ts_meta = res.get("data_timestamp_and_freshness", {})
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                timeframe=tf.value,
                data_timestamp=str(ts_meta.get("timestamp_utc")),
                data_status=str(ts_meta.get("freshness", "validated")),
                result={
                    "market_condition": res.get("market_condition"),
                    "strategy_evaluations": res.get("strategy_evaluations", []),
                    "signal": res.get("signal"),
                },
                warnings=list(res.get("reasons_and_limitations", [])),
            )
        except Exception as exc:
            return self._err(
                "evaluate_strategies", exc, market=market, instrument=symbol, timeframe=timeframe
            )

    def calculate_risk(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        market: str = "crypto",
        account_equity: float = 100_000.0,
        max_risk_pct: float = 1.0,
    ) -> dict[str, Any]:
        """Calculate deterministic position size, risk amount, and exposure limits."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = _parse_market(market)
            raw_dir = _reject_unsafe_text(direction, "direction", max_len=16).upper()
            if raw_dir not in _ALLOWED_DIRECTIONS:
                raise TradeMindError(
                    "Invalid trade direction.",
                    context={"direction": direction, "allowed": sorted(_ALLOWED_DIRECTIONS)},
                )
            norm_dir = "LONG" if raw_dir in ("LONG", "BUY") else "SHORT"
            if entry_price <= 0 or stop_loss <= 0 or entry_price == stop_loss:
                raise TradeMindError("entry_price and stop_loss must be positive and distinct.")
            if account_equity <= 0 or not (0 < max_risk_pct <= 10.0):
                raise TradeMindError("Invalid account_equity or max_risk_pct.")

            sizing = self._risk.calculate_position_size(
                direction=TradeDecision(norm_dir),
                entry_price=entry_price,
                stop_loss=stop_loss,
                spec=InstrumentSpec(symbol=clean_sym, asset_class=ac),
                portfolio=PortfolioState(account_equity=account_equity),
            )
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                data_status="calculated",
                result=sizing.model_dump(mode="json"),
                warnings=list(sizing.warnings),
            )
        except Exception as exc:
            return self._err("calculate_risk", exc, market=market, instrument=symbol)

    # ------------------------------------------------------------------
    # SIGNAL TOOLS
    # ------------------------------------------------------------------
    def generate_signal(
        self,
        symbol: str,
        market: str = "crypto",
        timeframe: str = "1h",
        limit: int = 100,
        account_equity: float = 100_000.0,
        max_risk_pct: float = 1.0,
    ) -> dict[str, Any]:
        """Generate a risk-governed BUY/SELL/NO_TRADE signal (never executes live orders)."""
        try:
            clean_sym = validate_tool_symbol(symbol)
            ac = _parse_market(market)
            tf = _parse_timeframe(timeframe)
            if not (1 <= limit <= 1000):
                raise TradeMindError("limit must be between 1 and 1000.", context={"limit": limit})
            res = self._run_with_reliability(
                "generate_signal",
                lambda: self._tools.evaluate_strategies_and_signal(
                    clean_sym,
                    market=ac.value,
                    timeframe=tf.value,
                    limit=limit,
                    account_equity=account_equity,
                    max_risk_pct=max_risk_pct,
                ),
            )
            ts_meta = res.get("data_timestamp_and_freshness", {})
            return self._ok(
                market=ac.value,
                instrument=clean_sym,
                timeframe=tf.value,
                data_timestamp=str(ts_meta.get("timestamp_utc")),
                data_status=str(ts_meta.get("freshness", "validated")),
                result=res,
                warnings=list(res.get("reasons_and_limitations", [])),
            )
        except Exception as exc:
            return self._err(
                "generate_signal", exc, market=market, instrument=symbol, timeframe=timeframe
            )

    def explain_signal(self, signal_id: str | None = None) -> dict[str, Any]:
        """Explain a tracked signal (or the latest signal) including rejection reasons."""
        try:
            if signal_id is not None and not _SAFE_ID_RE.match(signal_id.strip()):
                raise TradeMindError("Invalid signal_id format.")
            tracker_path = self._state_dir / "signal_tracker.json"
            tracker = (
                SignalTracker.load(tracker_path) if tracker_path.is_file() else SignalTracker()
            )
            records = sorted(tracker.list_records(), key=lambda r: r.generated_at, reverse=True)
            target = (
                next((r for r in records if r.signal_id == signal_id.strip()), None)
                if signal_id
                else (records[0] if records else None)
            )
            if target is None:
                raise TradeMindError(
                    "No matching signal found in signal tracker.",
                    context={"signal_id": signal_id},
                )
            return self._ok(
                market=target.asset_class,
                instrument=target.symbol,
                timeframe=target.timeframe,
                data_timestamp=target.generated_at.isoformat(),
                data_status="validated",
                result=target.model_dump(mode="json"),
            )
        except Exception as exc:
            return self._err("explain_signal", exc)

    def get_signal_history(self, symbol: str | None = None, limit: int = 20) -> dict[str, Any]:
        """Retrieve tracked signal history from local signal tracker state."""
        try:
            if not (1 <= limit <= 200):
                raise TradeMindError("limit must be between 1 and 200.", context={"limit": limit})
            clean_sym = validate_tool_symbol(symbol) if symbol else None
            tracker_path = self._state_dir / "signal_tracker.json"
            tracker = (
                SignalTracker.load(tracker_path) if tracker_path.is_file() else SignalTracker()
            )
            records = sorted(tracker.list_records(), key=lambda r: r.generated_at, reverse=True)
            if clean_sym:
                records = [r for r in records if r.symbol == clean_sym]
            sliced = [r.model_dump(mode="json") for r in records[:limit]]
            return self._ok(
                instrument=clean_sym,
                data_status="validated",
                result={"count": len(sliced), "records": sliced},
            )
        except Exception as exc:
            return self._err("get_signal_history", exc, instrument=symbol)

    # ------------------------------------------------------------------
    # PAPER TRADING TOOLS
    # ------------------------------------------------------------------
    def _load_paper(self) -> PaperTradingEngine:
        paper_path = self._state_dir / "paper_state.json"
        return (
            PaperTradingEngine.load_state(paper_path)
            if paper_path.is_file()
            else PaperTradingEngine()
        )

    def get_paper_account(self) -> dict[str, Any]:
        """Read-only summary of simulated paper-trading account balance and equity."""
        try:
            paper = self._load_paper()
            rep = paper.portfolio_report().model_dump(mode="json")
            return self._ok(
                market="paper",
                data_status="validated",
                result={
                    "simulated": True,
                    "initial_balance": rep["initial_balance"],
                    "cash_balance": rep["cash_balance"],
                    "reserved_capital": rep.get("reserved_capital", 0.0),
                    "total_equity": rep["total_equity"],
                    "realized_pnl": rep["realized_pnl"],
                    "unrealized_pnl": rep["unrealized_pnl"],
                    "max_drawdown_pct": rep["max_drawdown_pct"],
                    "open_positions_count": len(rep.get("open_positions", [])),
                },
            )
        except Exception as exc:
            return self._err("get_paper_account", exc, market="paper")

    def get_open_positions(self, symbol: str | None = None) -> dict[str, Any]:
        """List currently open simulated paper-trading positions."""
        try:
            clean_sym = validate_tool_symbol(symbol) if symbol else None
            paper = self._load_paper()
            positions = paper.portfolio_report().model_dump(mode="json").get("open_positions", [])
            if clean_sym:
                positions = [p for p in positions if p.get("symbol") == clean_sym]
            return self._ok(
                market="paper",
                instrument=clean_sym,
                data_status="validated",
                result={"simulated": True, "count": len(positions), "positions": positions},
            )
        except Exception as exc:
            return self._err("get_open_positions", exc, market="paper", instrument=symbol)

    def get_order_history(self, symbol: str | None = None, limit: int = 50) -> dict[str, Any]:
        """List simulated paper-trading order history."""
        try:
            if not (1 <= limit <= 500):
                raise TradeMindError("limit must be between 1 and 500.", context={"limit": limit})
            clean_sym = validate_tool_symbol(symbol) if symbol else None
            paper = self._load_paper()
            orders = paper.portfolio_report().model_dump(mode="json").get("order_history", [])
            if clean_sym:
                orders = [o for o in orders if o.get("symbol") == clean_sym]
            sliced = list(reversed(orders))[:limit]
            return self._ok(
                market="paper",
                instrument=clean_sym,
                data_status="validated",
                result={"simulated": True, "count": len(sliced), "orders": sliced},
            )
        except Exception as exc:
            return self._err("get_order_history", exc, market="paper", instrument=symbol)

    def get_performance_report(self) -> dict[str, Any]:
        """Compute forward paper-trading performance analytics."""
        try:
            paper = self._load_paper()
            tracker_path = self._state_dir / "signal_tracker.json"
            tracker = (
                SignalTracker.load(tracker_path) if tracker_path.is_file() else SignalTracker()
            )
            p_rep = paper.portfolio_report()
            perf = PerformanceAnalyticsEngine().analyze_paper_performance(
                signals=tracker.list_records(),
                paper_trades=p_rep.trade_history,
                order_history=p_rep.order_history,
                initial_balance=p_rep.initial_balance,
                max_drawdown_pct=p_rep.max_drawdown_pct,
            )
            return self._ok(
                market="paper",
                data_status="calculated",
                result={"simulated": True, **perf.model_dump(mode="json")},
            )
        except Exception as exc:
            return self._err("get_performance_report", exc, market="paper")

    # ------------------------------------------------------------------
    # MANUAL APPROVAL WORKFLOW TOOLS (NEVER BYPASS VALIDATION OR AUTO-EXECUTE)
    # ------------------------------------------------------------------
    def _approval_store(self) -> ApprovalWorkflowStore:
        return ApprovalWorkflowStore(self._state_dir / "signal_approvals.json")

    def list_pending_signals(self) -> dict[str, Any]:
        """List non-expired signal proposals currently awaiting manual review."""
        try:
            pending = self._approval_store().list_pending()
            return self._ok(
                market="approval",
                data_status="validated",
                result={
                    "count": len(pending),
                    "proposals": [p.model_dump(mode="json") for p in pending],
                },
            )
        except Exception as exc:
            return self._err("list_pending_signals", exc, market="approval")

    def get_signal_details(self, signal_id: str) -> dict[str, Any]:
        """Retrieve persisted proposal details for a specific signal ID."""
        try:
            clean_id = _reject_unsafe_text(signal_id, "signal_id", max_len=80)
            if not _SAFE_ID_RE.match(clean_id):
                raise TradeMindError("Invalid signal_id format.")
            prop = self._approval_store().get(clean_id)
            if prop is None:
                raise TradeMindError("Signal proposal not found.", context={"signal_id": clean_id})
            return self._ok(
                market=prop.market.value,
                instrument=prop.instrument,
                timeframe=prop.timeframe.value,
                data_timestamp=prop.signal_timestamp.isoformat(),
                data_status="validated",
                result=prop.model_dump(mode="json"),
            )
        except Exception as exc:
            return self._err("get_signal_details", exc, market="approval", instrument=signal_id)

    def approve_signal(
        self,
        signal_id: str,
        confirmation: str,
        expected_params_hash: str | None = None,
        mode: str = "paper",
    ) -> dict[str, Any]:
        """Explicitly approve a PENDING_REVIEW signal for paper/sandbox execution only."""
        try:
            clean_id = _reject_unsafe_text(signal_id, "signal_id", max_len=80)
            clean_conf = _reject_unsafe_text(confirmation, "confirmation", max_len=240)
            clean_mode = _reject_unsafe_text(mode, "mode", max_len=16).lower()
            if clean_mode == "live" or re.search(r"\blive\b", clean_conf, re.IGNORECASE):
                raise TradeMindError("Live execution approval is blocked in paper-only mode.")
            if clean_mode not in ("paper", "sandbox"):
                raise TradeMindError("mode must be 'paper' or 'sandbox'.")
            if clean_id.lower() not in clean_conf.lower() or "approve" not in clean_conf.lower():
                raise TradeMindError(
                    "Ambiguous confirmation: must explicitly include 'approve' "
                    "and the exact signal_id."
                )
            prop = self._approval_store().approve(
                clean_id, expected_params_hash=expected_params_hash, mode=clean_mode
            )
            return self._ok(
                market=prop.market.value,
                instrument=prop.instrument,
                timeframe=prop.timeframe.value,
                data_timestamp=prop.signal_timestamp.isoformat(),
                data_status="validated",
                result={"executed": False, "proposal": prop.model_dump(mode="json")},
            )
        except Exception as exc:
            return self._err("approve_signal", exc, market="approval", instrument=signal_id)

    def reject_signal(self, signal_id: str, reason: str = "Rejected by user.") -> dict[str, Any]:
        """Reject a PENDING_REVIEW signal and prevent future execution."""
        try:
            clean_id = _reject_unsafe_text(signal_id, "signal_id", max_len=80)
            clean_reason = _reject_unsafe_text(reason, "reason", max_len=240)
            prop = self._approval_store().reject(clean_id, reason=clean_reason)
            return self._ok(
                market=prop.market.value,
                instrument=prop.instrument,
                timeframe=prop.timeframe.value,
                data_status="validated",
                result=prop.model_dump(mode="json"),
            )
        except Exception as exc:
            return self._err("reject_signal", exc, market="approval", instrument=signal_id)

    def cancel_signal(self, signal_id: str, reason: str = "Cancelled by user.") -> dict[str, Any]:
        """Cancel a pending/approved signal (never claims cancellation if execution requested)."""
        try:
            clean_id = _reject_unsafe_text(signal_id, "signal_id", max_len=80)
            clean_reason = _reject_unsafe_text(reason, "reason", max_len=240)
            prop = self._approval_store().cancel(clean_id, reason=clean_reason)
            return self._ok(
                market=prop.market.value,
                instrument=prop.instrument,
                timeframe=prop.timeframe.value,
                data_status="validated",
                result=prop.model_dump(mode="json"),
            )
        except Exception as exc:
            return self._err("cancel_signal", exc, market="approval", instrument=signal_id)

    def get_approval_history(self, signal_id: str | None = None, limit: int = 50) -> dict[str, Any]:
        """Retrieve approval proposals and immutable ApprovalAuditEntry records."""
        try:
            if not (1 <= limit <= 500):
                raise TradeMindError("limit must be between 1 and 500.", context={"limit": limit})
            clean_id = (
                _reject_unsafe_text(signal_id, "signal_id", max_len=80) if signal_id else None
            )
            store = self._approval_store()
            proposals = store.list_history()
            if clean_id:
                proposals = [p for p in proposals if p.signal_id == clean_id]
            audit = store.list_audit_log(clean_id)[:limit]
            return self._ok(
                market="approval",
                instrument=clean_id,
                data_status="validated",
                result={
                    "proposals": [p.model_dump(mode="json") for p in proposals[:limit]],
                    "audit_log": [a.model_dump(mode="json") for a in audit],
                },
            )
        except Exception as exc:
            return self._err("get_approval_history", exc, market="approval", instrument=signal_id)

    def get_runtime_health(self) -> dict[str, Any]:
        """Verify local runtime health separately from external provider connectivity."""
        try:
            rep = check_runtime_health(state_dir=self._state_dir)
            return self._ok(
                market="system",
                data_status="validated",
                result=rep.model_dump(mode="json"),
                warnings=list(rep.notes),
            )
        except Exception as exc:
            return self._err("get_runtime_health", exc, market="system")

    def submit_approved_paper_order(
        self,
        signal_id: str,
        current_price: float,
        market_data_timestamp: str | None = None,
    ) -> dict[str, Any]:
        """Execute an explicitly approved proposal in paper mode via the central ExecutionGate."""
        try:
            clean_id = _reject_unsafe_text(signal_id, "signal_id", max_len=80)
            if current_price <= 0:
                raise TradeMindError(
                    "current_price must be positive.", context={"current_price": current_price}
                )
            ts = (
                _parse_iso_datetime(market_data_timestamp, "market_data_timestamp")
                if market_data_timestamp
                else datetime.now(tz=UTC)
            )
            store = self._approval_store()
            paper_path = self._state_dir / "paper_state.json"
            paper = (
                PaperTradingEngine.load_state(paper_path)
                if paper_path.is_file()
                else PaperTradingEngine()
            )
            gate = ExecutionGate(store)
            gate_rep = gate.execute_paper(
                clean_id,
                paper_engine=paper,
                current_price=current_price,
                market_data_timestamp=ts,
            )
            if gate_rep.allowed:
                paper.save_state(paper_path)
            return self._ok(
                market="paper",
                instrument=clean_id,
                data_status="validated",
                result=gate_rep.model_dump(mode="json"),
                warnings=[gate_rep.failure_reason] if gate_rep.failure_reason else [],
            )
        except Exception as exc:
            return self._err(
                "submit_approved_paper_order", exc, market="paper", instrument=signal_id
            )

    def get_backtest_results(self, backtest_id: str | None = None) -> dict[str, Any]:
        """Retrieve a persisted BacktestRecord by ID or list available backtest IDs."""
        try:
            bt_dir = self._state_dir / "backtests"
            if backtest_id is None:
                ids = sorted(p.stem for p in bt_dir.glob("BT-*.json")) if bt_dir.is_dir() else []
                return self._ok(
                    market="backtest",
                    data_status="validated",
                    result={"count": len(ids), "backtest_ids": ids},
                )
            clean_id = _reject_unsafe_text(backtest_id, "backtest_id", max_len=80)
            rec = BacktestStore(bt_dir).load(clean_id)
            return self._ok(
                market=rec.configuration.asset_class.value,
                instrument=rec.configuration.symbol,
                timeframe=rec.configuration.timeframe.value,
                data_status="validated",
                result=rec.model_dump(mode="json", exclude={"execution_records"}),
            )
        except Exception as exc:
            return self._err("get_backtest_results", exc, market="backtest", instrument=backtest_id)
