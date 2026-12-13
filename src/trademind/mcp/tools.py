"""Safe read-only MCP tool implementations for TradeMind AI."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from trademind.core.exceptions import TradeMindError
from trademind.core.models import OHLCVBar, Timeframe
from trademind.intelligence.analysis import TechnicalAnalysisEngine
from trademind.intelligence.calendar import build_economic_calendar_report
from trademind.intelligence.indicators import IndicatorEngine
from trademind.intelligence.news import NewsProcessor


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

    def get_market_price(self, symbol: str) -> dict[str, Any]:
        """Retrieve latest quote and freshness metadata for a symbol."""
        if self._market is None or not hasattr(self._market, "fetch_quote"):
            raise TradeMindError("No quote-capable market data adapter configured.")
        quote = self._market.fetch_quote(symbol)
        return dict(quote.model_dump(mode="json"))

    def get_historical_candles(
        self, symbol: str, timeframe: str = "1h", limit: int = 100
    ) -> list[dict[str, Any]]:
        """Retrieve normalized OHLCV historical candles."""
        if self._market is None or not hasattr(self._market, "fetch_ohlcv"):
            raise TradeMindError("No OHLCV-capable market data adapter configured.")
        tf = _parse_timeframe(timeframe)
        bars: list[OHLCVBar] = self._market.fetch_ohlcv(symbol, tf, limit=limit)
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
        if self._market is None or not hasattr(self._market, "fetch_ohlcv"):
            raise TradeMindError("No OHLCV-capable market data adapter configured.")
        tf = _parse_timeframe(timeframe)
        bars = self._market.fetch_ohlcv(symbol, tf, limit=limit)
        report = self._analysis_engine.analyze_report(symbol, tf, bars)
        return report.model_dump(mode="json")
