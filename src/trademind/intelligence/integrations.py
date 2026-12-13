"""Centralized read-only research provider factory with TTL caching."""

from __future__ import annotations

from typing import Any

from trademind.core.config import Settings, get_settings
from trademind.core.exceptions import ConfigurationError
from trademind.intelligence.cache import TTLCache, mark_attribution_cached
from trademind.intelligence.calendar import (
    FinnhubCalendarAdapter,
    FMPCalendarAdapter,
    FREDAdapter,
    TradingEconomicsCalendarAdapter,
)
from trademind.intelligence.market_data import (
    AlphaVantageAdapter,
    BinanceAdapter,
    CoinGeckoAdapter,
    FinnhubAdapter,
    FMPAdapter,
    MarketDataRegistry,
    MarketQuote,
)
from trademind.intelligence.news import (
    FinnhubNewsAdapter,
    FMPNewsAdapter,
    MarketNewsAPIAdapter,
    NewsAPIAdapter,
    OfficialRSSNewsAdapter,
)


def _secret_value(secret: Any) -> str | None:
    if secret is None:
        return None
    val = str(secret.get_secret_value()).strip()
    return val or None


class IntegrationManager:
    """Builds and caches read-only Layer 2 providers from Settings.

    Strictly isolated from Layer 3 live execution credentials.
    """

    def __init__(
        self, settings: Settings | None = None, *, cache_ttl_seconds: float = 30.0
    ) -> None:
        self.settings = settings or get_settings()
        self.quote_cache: TTLCache[MarketQuote] = TTLCache(default_ttl_seconds=cache_ttl_seconds)

    def build_market_data_adapter(self, provider: str | None = None) -> Any:
        cfg = self.settings.market_data
        target = (provider or cfg.provider).strip().lower()
        key = _secret_value(cfg.api_key)
        timeout = float(cfg.timeout_seconds)

        if target == "binance":
            return BinanceAdapter(
                base_url=cfg.base_url or "https://api.binance.com",
                api_key=key,
                timeout_seconds=timeout,
            )
        if target == "coingecko":
            return CoinGeckoAdapter(
                base_url=cfg.base_url or "https://api.coingecko.com/api/v3",
                api_key=key,
                timeout_seconds=timeout,
            )
        if target == "alphavantage":
            if not key:
                raise ConfigurationError("Alpha Vantage requires TRADEMIND_MARKET_DATA__API_KEY.")
            return AlphaVantageAdapter(
                base_url=cfg.base_url or "https://www.alphavantage.co",
                api_key=key,
                timeout_seconds=timeout,
            )
        if target == "finnhub":
            if not key:
                raise ConfigurationError("Finnhub requires TRADEMIND_MARKET_DATA__API_KEY.")
            return FinnhubAdapter(
                base_url=cfg.base_url or "https://finnhub.io/api/v1",
                api_key=key,
                timeout_seconds=timeout,
            )
        if target == "fmp":
            if not key:
                raise ConfigurationError("FMP requires TRADEMIND_MARKET_DATA__API_KEY.")
            return FMPAdapter(
                base_url=cfg.base_url or "https://financialmodelingprep.com/stable",
                api_key=key,
                timeout_seconds=timeout,
            )
        raise ConfigurationError(
            "Unsupported or unconfigured market data provider.",
            context={"provider": target},
        )

    def build_news_adapter(self, provider: str | None = None) -> Any:
        cfg = self.settings.news
        target = (provider or cfg.provider).strip().lower()
        key = _secret_value(cfg.api_key)
        timeout = float(cfg.timeout_seconds)

        if target == "official_rss":
            return OfficialRSSNewsAdapter(timeout_seconds=timeout)
        if target == "finnhub":
            if not key:
                raise ConfigurationError("Finnhub news requires TRADEMIND_NEWS__API_KEY.")
            return FinnhubNewsAdapter(api_key=key, timeout_seconds=timeout)
        if target == "newsapi":
            if not key:
                raise ConfigurationError("NewsAPI requires TRADEMIND_NEWS__API_KEY.")
            return NewsAPIAdapter(api_key=key, timeout_seconds=timeout)
        if target == "fmp":
            if not key:
                raise ConfigurationError("FMP news requires TRADEMIND_NEWS__API_KEY.")
            return FMPNewsAdapter(api_key=key, timeout_seconds=timeout)
        if target == "marketnewsapi":
            if not key:
                raise ConfigurationError("MarketNewsAPI requires TRADEMIND_NEWS__API_KEY.")
            return MarketNewsAPIAdapter(api_key=key, timeout_seconds=timeout)
        raise ConfigurationError(
            "Unsupported or unconfigured news provider.",
            context={"provider": target},
        )

    def build_calendar_adapter(self, provider: str | None = None) -> Any:
        cfg = self.settings.calendar
        target = (provider or cfg.provider).strip().lower()
        key = _secret_value(cfg.api_key)
        timeout = float(cfg.timeout_seconds)

        if target == "finnhub":
            if not key:
                raise ConfigurationError("Finnhub calendar requires TRADEMIND_CALENDAR__API_KEY.")
            return FinnhubCalendarAdapter(api_key=key, timeout_seconds=timeout)
        if target == "fmp":
            if not key:
                raise ConfigurationError("FMP calendar requires TRADEMIND_CALENDAR__API_KEY.")
            return FMPCalendarAdapter(api_key=key, timeout_seconds=timeout)
        if target == "tradingeconomics":
            if not key:
                raise ConfigurationError("Trading Economics requires TRADEMIND_CALENDAR__API_KEY.")
            return TradingEconomicsCalendarAdapter(api_key=key, timeout_seconds=timeout)
        if target == "fred":
            if not key:
                raise ConfigurationError("FRED requires TRADEMIND_CALENDAR__API_KEY.")
            return FREDAdapter(api_key=key, timeout_seconds=timeout)
        raise ConfigurationError(
            "Unsupported or unconfigured calendar provider.",
            context={"provider": target},
        )

    def get_cached_or_fetch_quote(self, adapter: Any, symbol: str) -> MarketQuote:
        """Return cached quote marked CACHED, or fetch fresh and store in cache."""
        cache_key = f"{adapter.provider_name}:{symbol.upper()}"
        hit = self.quote_cache.get(cache_key)
        if hit is not None:
            cached_quote = hit.value
            return cached_quote.model_copy(
                update={"attribution": mark_attribution_cached(cached_quote.attribution)}
            )
        fresh: MarketQuote = adapter.fetch_quote(symbol)
        self.quote_cache.set(cache_key, fresh)
        return fresh

    def build_registry(self) -> MarketDataRegistry:
        """Register public or configured market-data providers for health checks."""
        registry = MarketDataRegistry()
        cfg = self.settings.market_data
        if cfg.provider != "none":
            registry.register(self.build_market_data_adapter())
        return registry
