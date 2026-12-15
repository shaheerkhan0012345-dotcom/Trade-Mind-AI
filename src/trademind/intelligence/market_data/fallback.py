"""Provider fallback & cached OHLCV client with explicit source attribution."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.exceptions import MarketDataError
from trademind.core.logging import get_logger
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.execution.reliability import ProviderCircuitBreaker
from trademind.intelligence.cache import TTLCache
from trademind.intelligence.market_data.normalizer import DataQualityTier, MarketDataNormalizer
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
        circuit_breaker: ProviderCircuitBreaker | None = None,
        normalizer: MarketDataNormalizer | None = None,
    ) -> None:
        if not providers:
            raise MarketDataError("FallbackMarketDataClient requires at least one provider.")
        self._providers = providers
        self._cache: TTLCache[FallbackFetchResult] = TTLCache(default_ttl_seconds=cache_ttl_seconds)
        self._cb = circuit_breaker
        self._normalizer = normalizer

    def fetch_ohlcv(
        self,
        symbol: str,
        *,
        asset_class: AssetClass,
        timeframe: Timeframe,
        limit: int = 100,
        expected_reference_price: float | None = None,
        max_price_deviation_pct: float = 15.0,
        now: datetime | None = None,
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
                if self._cb is not None:
                    self._cb.ensure_closed(prov_name)
                mapped = map_symbol_for_provider(
                    symbol, asset_class=asset_class, provider=prov_name
                )
                bars = adapter.fetch_ohlcv(mapped, timeframe, limit=limit)
                if not bars:
                    raise MarketDataError(
                        "Provider returned empty OHLCV series.",
                        context={"provider": prov_name, "symbol": mapped},
                    )
                if any(b.timeframe != timeframe for b in bars):
                    raise MarketDataError(
                        "Provider returned incompatible timeframe bars.",
                        context={"provider": prov_name, "expected": timeframe.value},
                    )
                if self._normalizer is not None:
                    norm = self._normalizer.normalize(
                        bars, asset_class=asset_class, provider=prov_name, now=now
                    )
                    if norm.quality_tier in (
                        DataQualityTier.MISSING,
                        DataQualityTier.INVALID,
                        DataQualityTier.STALE,
                    ):
                        raise MarketDataError(
                            f"Fallback data quality inadequate ({norm.quality_tier.value}).",
                            context={"provider": prov_name, "issues": norm.issues},
                        )
                if expected_reference_price is not None and expected_reference_price > 0:
                    dev_pct = (
                        abs(bars[-1].close - expected_reference_price)
                        / expected_reference_price
                        * 100.0
                    )
                    if dev_pct > max_price_deviation_pct:
                        raise MarketDataError(
                            f"Price consistency check failed ({dev_pct:.2f}% deviation).",
                            context={"provider": prov_name, "deviation_pct": dev_pct},
                        )
                if self._cb is not None:
                    self._cb.record_success(prov_name, now=now)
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
                if self._cb is not None:
                    self._cb.record_failure(prov_name, str(exc), now=now)
                msg = f"{prov_name}: {exc}"
                errors.append(msg)
                logger.warning("Market-data provider failed (%s); trying next if available.", msg)

        raise MarketDataError(
            "All configured market-data providers failed.",
            context={"symbol": symbol, "attempted": attempted, "errors": errors},
        )
