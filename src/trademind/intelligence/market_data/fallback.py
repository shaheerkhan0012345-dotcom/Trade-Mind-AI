"""Provider fallback & cached OHLCV client with explicit source attribution."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from trademind.core.exceptions import MarketDataError
from trademind.core.logging import get_logger
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.cache import TTLCache
from trademind.intelligence.market_data.symbols import map_symbol_for_provider

logger = get_logger("intelligence.market_data.fallback")


class FallbackFetchResult(BaseModel):
    """Result of multi-provider OHLCV retrieval with explicit provenance."""

    selected_provider: str
    mapped_symbol: str
    bars: list[OHLCVBar] = Field(default_factory=list)
    from_cache: bool = False
    fallback_used: bool = False
    fallback_reason: str | None = None
    attempted_providers: list[str] = Field(default_factory=list)


class FallbackMarketDataClient:
    """Tries ordered providers without mixing bars, caching results with explicit provenance."""

    def __init__(
        self,
        providers: list[Any],
        *,
        cache_ttl_seconds: float = 30.0,
    ) -> None:
        if not providers:
            raise MarketDataError("FallbackMarketDataClient requires at least one provider.")
        self._providers = providers
        self._cache: TTLCache[FallbackFetchResult] = TTLCache(default_ttl_seconds=cache_ttl_seconds)

    def fetch_ohlcv(
        self,
        symbol: str,
        *,
        asset_class: AssetClass,
        timeframe: Timeframe,
        limit: int = 100,
    ) -> FallbackFetchResult:
        cache_key = f"{asset_class.value}:{symbol.upper()}:{timeframe.value}:{limit}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached.value.model_copy(update={"from_cache": True})

        attempted: list[str] = []
        errors: list[str] = []

        for idx, adapter in enumerate(self._providers):
            prov_name = str(getattr(adapter, "provider_name", f"provider_{idx}"))
            attempted.append(prov_name)
            try:
                mapped = map_symbol_for_provider(
                    symbol, asset_class=asset_class, provider=prov_name
                )
                bars = adapter.fetch_ohlcv(mapped, timeframe, limit=limit)
                if not bars:
                    raise MarketDataError(
                        "Provider returned empty OHLCV series.",
                        context={"provider": prov_name, "symbol": mapped},
                    )
                res = FallbackFetchResult(
                    selected_provider=prov_name,
                    mapped_symbol=mapped,
                    bars=bars,
                    from_cache=False,
                    fallback_used=(idx > 0),
                    fallback_reason="; ".join(errors) if idx > 0 else None,
                    attempted_providers=attempted,
                )
                self._cache.set(cache_key, res)
                return res
            except Exception as exc:
                msg = f"{prov_name}: {exc}"
                errors.append(msg)
                logger.warning("Market-data provider failed (%s); trying next if available.", msg)

        raise MarketDataError(
            "All configured market-data providers failed.",
            context={"symbol": symbol, "attempted": attempted, "errors": errors},
        )
