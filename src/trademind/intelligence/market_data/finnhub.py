"""Finnhub adapter for equities, quotes, company profiles, metrics, and earnings."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.market_data.base import BaseMarketDataAdapter, normalize_timestamp
from trademind.intelligence.market_data.schemas import (
    EquityFundamentals,
    MarketQuote,
    ProviderHealthStatus,
)

_FINNHUB_RESOLUTIONS: dict[Timeframe, str] = {
    Timeframe.M1: "1",
    Timeframe.M5: "5",
    Timeframe.M15: "15",
    Timeframe.M30: "30",
    Timeframe.H1: "60",
    Timeframe.H4: "240",
    Timeframe.D1: "D",
    Timeframe.W1: "W",
}


class FinnhubAdapter(BaseMarketDataAdapter):
    """Adapter for Finnhub REST API v1 using X-Finnhub-Token header."""

    provider_name = "finnhub"

    def __init__(
        self,
        *,
        base_url: str = "https://finnhub.io/api/v1",
        api_key: str,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
        min_request_interval_seconds: float = 0.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise MarketDataError("Finnhub requires a non-empty API key.")
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            min_request_interval_seconds=min_request_interval_seconds,
            transport=transport,
        )

    def _default_headers(self) -> dict[str, str]:
        headers = super()._default_headers()
        if self._api_key:
            headers["X-Finnhub-Token"] = self._api_key
        return headers

    def fetch_quote(
        self, symbol: str, *, asset_class: AssetClass = AssetClass.EQUITY
    ) -> MarketQuote:
        """Fetch latest quote from GET /quote."""
        clean_symbol = self._validate_symbol(symbol).upper()
        data = self._request_json("GET", "/quote", params={"symbol": clean_symbol})
        if not isinstance(data, dict) or not data.get("c"):
            raise MarketDataError(
                "Invalid Finnhub /quote response.", context={"symbol": clean_symbol}
            )

        ts = normalize_timestamp(int(data.get("t", int(datetime.now(tz=UTC).timestamp()))))
        return MarketQuote(
            symbol=clean_symbol,
            asset_class=asset_class,
            last_price=float(data["c"]),
            change_pct_24h=float(data["dp"]) if data.get("dp") is not None else None,
            attribution=self._build_attribution("/quote", ts),
        )

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: Timeframe,
        limit: int = 100,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> list[OHLCVBar]:
        """Fetch OHLCV candles from GET /stock/candle."""
        clean_symbol = self._validate_symbol(symbol).upper()
        validated_limit = self._validate_limit(limit, min_val=1, max_val=2000)
        to_ts = (
            int(end_time.astimezone(UTC).timestamp())
            if end_time
            else int(datetime.now(tz=UTC).timestamp())
        )
        seconds_per_bar = {
            Timeframe.M1: 60,
            Timeframe.M5: 300,
            Timeframe.M15: 900,
            Timeframe.M30: 1800,
            Timeframe.H1: 3600,
            Timeframe.H4: 14400,
            Timeframe.D1: 86400,
            Timeframe.W1: 604800,
        }[timeframe]
        from_ts = (
            int(start_time.astimezone(UTC).timestamp())
            if start_time
            else to_ts - (validated_limit * seconds_per_bar * 2)
        )

        data = self._request_json(
            "GET",
            "/stock/candle",
            params={
                "symbol": clean_symbol,
                "resolution": _FINNHUB_RESOLUTIONS[timeframe],
                "from": from_ts,
                "to": to_ts,
            },
        )
        if not isinstance(data, dict) or data.get("s") != "ok":
            raise MarketDataError(
                "Finnhub /stock/candle returned no data.",
                context={
                    "symbol": clean_symbol,
                    "status": data.get("s") if isinstance(data, dict) else None,
                },
            )

        bars = [
            OHLCVBar(
                symbol=clean_symbol,
                timeframe=timeframe,
                timestamp=normalize_timestamp(int(t)),
                open=float(o),
                high=float(h),
                low=float(lo),
                close=float(c),
                volume=float(v),
            )
            for t, o, h, lo, c, v in zip(
                data["t"], data["o"], data["h"], data["l"], data["c"], data["v"], strict=True
            )
        ]
        return bars[-validated_limit:]

    def fetch_fundamentals(self, symbol: str) -> EquityFundamentals:
        """Combine /stock/profile2 and /stock/metric for company fundamentals."""
        clean_symbol = self._validate_symbol(symbol).upper()
        profile = self._request_json("GET", "/stock/profile2", params={"symbol": clean_symbol})
        if not isinstance(profile, dict) or not profile.get("name"):
            raise MarketDataError(
                "Finnhub /stock/profile2 not found.", context={"symbol": clean_symbol}
            )

        metric_payload = self._request_json(
            "GET", "/stock/metric", params={"symbol": clean_symbol, "metric": "all"}
        )
        metrics = metric_payload.get("metric", {}) if isinstance(metric_payload, dict) else {}

        return EquityFundamentals(
            symbol=clean_symbol,
            company_name=str(profile["name"]),
            exchange=profile.get("exchange"),
            sector=profile.get("finnhubIndustry"),
            market_cap=(
                float(profile["marketCapitalization"]) * 1_000_000.0
                if profile.get("marketCapitalization") is not None
                else None
            ),
            eps=float(metrics["epsTTM"]) if metrics.get("epsTTM") is not None else None,
            pe_ratio=float(metrics["peTTM"]) if metrics.get("peTTM") is not None else None,
            dividend_yield_pct=(
                float(metrics["dividendYieldIndicatedAnnual"])
                if metrics.get("dividendYieldIndicatedAnnual") is not None
                else None
            ),
            attribution=self._build_attribution(
                "/stock/profile2", datetime.now(tz=UTC), is_delayed_feed=True
            ),
        )

    def health_check(self) -> ProviderHealthStatus:
        return self._health_probe("/quote", params={"symbol": "AAPL"})
