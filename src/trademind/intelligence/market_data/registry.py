"""Provider registry, health checks, and strict data-freshness enforcement."""

from __future__ import annotations

from typing import Protocol

from trademind.core.exceptions import MarketDataError
from trademind.intelligence.market_data.schemas import (
    DataFreshness,
    ProviderAttribution,
    ProviderHealthStatus,
)


class HealthCheckableProvider(Protocol):
    provider_name: str

    def health_check(self) -> ProviderHealthStatus: ...


class MarketDataRegistry:
    """Central registry for market-data adapters with health and freshness checks."""

    def __init__(self) -> None:
        self._providers: dict[str, HealthCheckableProvider] = {}

    def register(self, provider: HealthCheckableProvider) -> None:
        self._providers[provider.provider_name] = provider

    def get(self, name: str) -> HealthCheckableProvider:
        if name not in self._providers:
            raise MarketDataError(
                "Market data provider is not registered.",
                context={"provider": name, "registered": sorted(self._providers.keys())},
            )
        return self._providers[name]

    def list_providers(self) -> list[str]:
        return sorted(self._providers.keys())

    def check_all_health(self) -> dict[str, ProviderHealthStatus]:
        return {name: provider.health_check() for name, provider in self._providers.items()}


def assert_realtime_or_allowed(
    attribution: ProviderAttribution,
    *,
    allow_delayed: bool = False,
    allow_cached: bool = False,
) -> None:
    """Ensure delayed, cached, or stale data is never presented as real-time."""
    freshness = attribution.freshness
    if freshness == DataFreshness.REAL_TIME:
        return
    if freshness == DataFreshness.DELAYED and allow_delayed:
        return
    if freshness == DataFreshness.CACHED and allow_cached:
        return
    raise MarketDataError(
        f"Data freshness '{freshness.value}' does not meet timeliness requirement.",
        context={
            "provider": attribution.provider,
            "endpoint": attribution.endpoint,
            "freshness": freshness.value,
            "delay_seconds": attribution.delay_seconds,
        },
    )
