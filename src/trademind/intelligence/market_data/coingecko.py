"""CoinGecko API v3 adapter for crypto market cap, supply, and dominance."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.market_data.base import BaseMarketDataAdapter, normalize_timestamp
from trademind.intelligence.market_data.schemas import (
    CryptoMarketMetrics,
    ProviderHealthStatus,
)

_STABLECOIN_SYMBOLS = frozenset({"USDT", "USDC", "DAI", "FDUSD", "TUSD", "USDE", "PYUSD"})


class CoinGeckoAdapter(BaseMarketDataAdapter):
    """Adapter for CoinGecko REST API v3 (Demo or Pro)."""

    provider_name = "coingecko"

    def __init__(
        self,
        *,
        base_url: str = "https://api.coingecko.com/api/v3",
        api_key: str | None = None,
        is_pro: bool = False,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
        min_request_interval_seconds: float = 0.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            min_request_interval_seconds=min_request_interval_seconds,
            transport=transport,
        )
        self._is_pro = is_pro

    def _default_headers(self) -> dict[str, str]:
        headers = super()._default_headers()
        if self._api_key:
            header_name = "x-cg-pro-api-key" if self._is_pro else "x-cg-demo-api-key"
            headers[header_name] = self._api_key
        return headers

    def fetch_global_dominance(self) -> dict[str, float]:
        """Fetch global crypto market cap dominance percentages from GET /global."""
        payload = self._request_json("GET", "/global")
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        pct_map = data.get("market_cap_percentage", {})
        if not isinstance(pct_map, dict) or not pct_map:
            raise MarketDataError("Unexpected CoinGecko /global response payload.")
        return {str(k).upper(): float(v) for k, v in pct_map.items()}

    def fetch_markets(
        self,
        *,
        vs_currency: str = "usd",
        per_page: int = 25,
        page: int = 1,
        ids: list[str] | None = None,
    ) -> list[CryptoMarketMetrics]:
        """Fetch paginated coin market cap, volume, and supply from /coins/markets."""
        validated_per_page = self._validate_limit(per_page, min_val=1, max_val=250)
        if page < 1:
            raise MarketDataError("Page must be >= 1.", context={"page": page})

        params: dict[str, Any] = {
            "vs_currency": vs_currency.lower(),
            "order": "market_cap_desc",
            "per_page": validated_per_page,
            "page": page,
            "sparkline": "false",
        }
        if ids:
            params["ids"] = ",".join(ids)

        rows = self._request_json("GET", "/coins/markets", params=params)
        if not isinstance(rows, list):
            raise MarketDataError("Unexpected CoinGecko /coins/markets payload.")

        results: list[CryptoMarketMetrics] = []
        for row in rows:
            sym = str(row["symbol"]).upper()
            raw_ts = row.get("last_updated") or datetime.now(tz=UTC)
            ts = normalize_timestamp(raw_ts)
            results.append(
                CryptoMarketMetrics(
                    symbol=sym,
                    coin_id=str(row.get("id", "")),
                    price_usd=float(row["current_price"]),
                    market_cap_usd=float(row["market_cap"])
                    if row.get("market_cap") is not None
                    else None,
                    volume_24h_usd=float(row["total_volume"])
                    if row.get("total_volume") is not None
                    else None,
                    circulating_supply=(
                        float(row["circulating_supply"])
                        if row.get("circulating_supply") is not None
                        else None
                    ),
                    total_supply=(
                        float(row["total_supply"]) if row.get("total_supply") is not None else None
                    ),
                    max_supply=float(row["max_supply"])
                    if row.get("max_supply") is not None
                    else None,
                    is_stablecoin=sym in _STABLECOIN_SYMBOLS,
                    attribution=self._build_attribution(
                        "/coins/markets", ts, realtime_max_age_seconds=120.0
                    ),
                )
            )
        return results

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: Timeframe,
        limit: int = 30,
    ) -> list[OHLCVBar]:
        """Fetch OHLC bars from /coins/{id}/ohlc (volume unavailable on this endpoint -> 0.0)."""
        coin_id = self._validate_symbol(symbol).lower()
        days_map = {
            Timeframe.M1: "1",
            Timeframe.M5: "1",
            Timeframe.M15: "1",
            Timeframe.M30: "1",
            Timeframe.H1: "7",
            Timeframe.H4: "30",
            Timeframe.D1: "90",
            Timeframe.W1: "365",
        }
        rows = self._request_json(
            "GET",
            f"/coins/{coin_id}/ohlc",
            params={"vs_currency": "usd", "days": days_map[timeframe]},
        )
        if not isinstance(rows, list):
            raise MarketDataError(
                "Unexpected CoinGecko /ohlc payload.", context={"coin_id": coin_id}
            )

        bars = [
            OHLCVBar(
                symbol=coin_id.upper(),
                timeframe=timeframe,
                timestamp=normalize_timestamp(int(row[0])),
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=0.0,
            )
            for row in rows
        ]
        _ = AssetClass.CRYPTO
        return bars[-self._validate_limit(limit, min_val=1, max_val=1000) :]

    def health_check(self) -> ProviderHealthStatus:
        return self._health_probe("/ping")
