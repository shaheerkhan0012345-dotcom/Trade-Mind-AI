"""Binance Spot and USDS-M Futures market-data adapter."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.market_data.base import BaseMarketDataAdapter, normalize_timestamp
from trademind.intelligence.market_data.schemas import (
    CryptoMarketMetrics,
    MarketQuote,
    ProviderHealthStatus,
)

_BINANCE_INTERVALS: dict[Timeframe, str] = {
    Timeframe.M1: "1m",
    Timeframe.M5: "5m",
    Timeframe.M15: "15m",
    Timeframe.M30: "30m",
    Timeframe.H1: "1h",
    Timeframe.H4: "4h",
    Timeframe.D1: "1d",
    Timeframe.W1: "1w",
}


class BinanceAdapter(BaseMarketDataAdapter):
    """Adapter for Binance Spot (api.binance.com) and Futures (fapi.binance.com)."""

    provider_name = "binance"

    def __init__(
        self,
        *,
        base_url: str = "https://api.binance.com",
        futures_base_url: str = "https://fapi.binance.com",
        api_key: str | None = None,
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
        self._futures_client = httpx.Client(
            base_url=futures_base_url.rstrip("/"),
            timeout=timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        super().close()
        self._futures_client.close()

    def _default_headers(self) -> dict[str, str]:
        headers = super()._default_headers()
        if self._api_key:
            headers["X-MBX-APIKEY"] = self._api_key
        return headers

    @staticmethod
    def _normalize_symbol(symbol: str) -> str:
        return symbol.replace("/", "").replace("-", "").upper()

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: Timeframe,
        limit: int = 100,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        exclude_forming: bool = False,
    ) -> list[OHLCVBar]:
        """Fetch Spot OHLCV candles from GET /api/v3/klines with pagination."""
        clean_symbol = self._normalize_symbol(self._validate_symbol(symbol))
        total_limit = self._validate_limit(limit, min_val=1, max_val=5000)
        interval = _BINANCE_INTERVALS[timeframe]

        bars: list[OHLCVBar] = []
        start_ms = int(start_time.astimezone(UTC).timestamp() * 1000) if start_time else None
        end_time_ms: int | None = (
            int(end_time.astimezone(UTC).timestamp() * 1000) if end_time else None
        )
        now_ms = int(datetime.now(tz=UTC).timestamp() * 1000)

        while len(bars) < total_limit:
            batch_size = min(1000, total_limit - len(bars))
            params: dict[str, Any] = {
                "symbol": clean_symbol,
                "interval": interval,
                "limit": batch_size,
            }
            if start_ms is not None:
                params["startTime"] = start_ms
            if end_time_ms is not None:
                params["endTime"] = end_time_ms

            raw = self._request_json("GET", "/api/v3/klines", params=params)
            if not isinstance(raw, list) or not raw:
                break

            batch_bars: list[OHLCVBar] = []
            for row in raw:
                if exclude_forming and len(row) > 6 and int(row[6]) > now_ms:
                    continue
                batch_bars.append(
                    OHLCVBar(
                        symbol=clean_symbol,
                        timeframe=timeframe,
                        timestamp=normalize_timestamp(int(row[0])),
                        open=float(row[1]),
                        high=float(row[2]),
                        low=float(row[3]),
                        close=float(row[4]),
                        volume=float(row[5]),
                    )
                )
            bars = batch_bars + bars if end_time_ms is not None else batch_bars
            if len(raw) < batch_size:
                break
            earliest_open_ms = int(raw[0][0])
            if start_ms is not None and earliest_open_ms <= start_ms:
                break
            end_time_ms = earliest_open_ms - 1

        return bars[-total_limit:]

    def fetch_quote(self, symbol: str) -> MarketQuote:
        """Fetch 24h ticker quote from GET /api/v3/ticker/24hr."""
        clean_symbol = self._normalize_symbol(self._validate_symbol(symbol))
        data = self._request_json("GET", "/api/v3/ticker/24hr", params={"symbol": clean_symbol})
        if not isinstance(data, dict) or "lastPrice" not in data:
            raise MarketDataError(
                "Unexpected Binance 24h ticker payload.",
                context={"symbol": clean_symbol},
            )
        bid = float(data["bidPrice"]) if float(data.get("bidPrice", 0)) > 0 else None
        ask = float(data["askPrice"]) if float(data.get("askPrice", 0)) > 0 else None
        spread = (
            round(ask - bid, 8) if (bid is not None and ask is not None and ask >= bid) else None
        )
        ts = normalize_timestamp(
            int(data.get("closeTime", int(datetime.now(tz=UTC).timestamp() * 1000)))
        )
        return MarketQuote(
            symbol=clean_symbol,
            asset_class=AssetClass.CRYPTO,
            last_price=float(data["lastPrice"]),
            bid=bid,
            ask=ask,
            spread=spread,
            volume_24h=float(data.get("quoteVolume", 0.0)),
            change_pct_24h=float(data.get("priceChangePercent", 0.0)),
            currency="USDT",
            attribution=self._build_attribution("/api/v3/ticker/24hr", ts),
        )

    def fetch_futures_metrics(self, symbol: str) -> CryptoMarketMetrics:
        """Fetch USDS-M open interest and latest funding rate via shared HTTP retry layer."""
        clean_symbol = self._normalize_symbol(self._validate_symbol(symbol))
        oi_data = self._request_json(
            "GET",
            "/fapi/v1/openInterest",
            params={"symbol": clean_symbol},
            client=self._futures_client,
        )
        if not isinstance(oi_data, dict) or "openInterest" not in oi_data:
            raise MarketDataError(
                "Unexpected Binance futures openInterest payload.",
                context={"symbol": clean_symbol},
            )

        fr_list = self._request_json(
            "GET",
            "/fapi/v1/fundingRate",
            params={"symbol": clean_symbol, "limit": 1},
            client=self._futures_client,
        )
        if not isinstance(fr_list, list):
            raise MarketDataError(
                "Unexpected Binance futures fundingRate payload.",
                context={"symbol": clean_symbol},
            )
        latest_fr = (
            float(fr_list[-1]["fundingRate"])
            if fr_list and isinstance(fr_list[-1], dict) and "fundingRate" in fr_list[-1]
            else None
        )
        mark_or_quote = self.fetch_quote(clean_symbol)
        ts = normalize_timestamp(
            int(oi_data.get("time", int(datetime.now(tz=UTC).timestamp() * 1000)))
        )

        return CryptoMarketMetrics(
            symbol=clean_symbol,
            price_usd=mark_or_quote.last_price,
            volume_24h_usd=mark_or_quote.volume_24h,
            funding_rate=latest_fr,
            open_interest=float(oi_data["openInterest"]),
            attribution=self._build_attribution("/fapi/v1/openInterest", ts),
        )

    def health_check(self) -> ProviderHealthStatus:
        return self._health_probe("/api/v3/ping")
