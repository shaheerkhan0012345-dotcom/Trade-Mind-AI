"""Alpha Vantage adapter for equities, forex, fundamentals, and commodities."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.market_data.base import BaseMarketDataAdapter, normalize_timestamp
from trademind.intelligence.market_data.schemas import (
    CommodityCategory,
    CommodityMetrics,
    EquityFundamentals,
    MarketQuote,
    ProviderHealthStatus,
)

_COMMODITY_CATALOG: dict[str, tuple[str, CommodityCategory, str]] = {
    "WTI": ("Crude Oil (WTI)", CommodityCategory.ENERGY, "USD per barrel"),
    "BRENT": ("Crude Oil (Brent)", CommodityCategory.ENERGY, "USD per barrel"),
    "NATURAL_GAS": ("Henry Hub Natural Gas", CommodityCategory.ENERGY, "USD per MMBtu"),
    "COPPER": ("Global Copper", CommodityCategory.METALS, "USD per metric ton"),
    "WHEAT": ("Global Wheat", CommodityCategory.AGRICULTURE, "USD per metric ton"),
    "CORN": ("Global Corn", CommodityCategory.AGRICULTURE, "USD per metric ton"),
}


class AlphaVantageAdapter(BaseMarketDataAdapter):
    """Adapter for Alpha Vantage REST API (requires API key)."""

    provider_name = "alphavantage"

    def __init__(
        self,
        *,
        base_url: str = "https://www.alphavantage.co",
        api_key: str,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
        min_request_interval_seconds: float = 0.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise MarketDataError("Alpha Vantage requires a non-empty API key.")
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            min_request_interval_seconds=min_request_interval_seconds,
            transport=transport,
        )

    def _query(self, function: str, **extra: Any) -> dict[str, Any]:
        params = {"function": function, "apikey": self._api_key, **extra}
        payload = self._request_json("GET", "/query", params=params)
        if not isinstance(payload, dict):
            raise MarketDataError(
                "Unexpected Alpha Vantage response.", context={"function": function}
            )
        if "Error Message" in payload:
            raise MarketDataError(str(payload["Error Message"]), context={"function": function})
        if "Note" in payload or "Information" in payload:
            msg = payload.get("Note") or payload.get("Information")
            raise MarketDataError(
                f"Alpha Vantage rate/plan notice: {msg}", context={"function": function}
            )
        return payload

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: Timeframe,
        limit: int = 100,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> list[OHLCVBar]:
        """Fetch daily equity OHLCV bars via TIME_SERIES_DAILY."""
        if timeframe != Timeframe.D1:
            raise MarketDataError(
                "AlphaVantageAdapter.fetch_ohlcv supports D1 daily bars on standard tier.",
                context={"timeframe": timeframe.value},
            )
        clean_symbol = self._validate_symbol(symbol).upper()
        validated_limit = self._validate_limit(limit, min_val=1, max_val=5000)
        outputsize = "full" if (validated_limit > 100 or start_time is not None) else "compact"

        payload = self._query("TIME_SERIES_DAILY", symbol=clean_symbol, outputsize=outputsize)
        series = payload.get("Time Series (Daily)")
        if not isinstance(series, dict) or not series:
            raise MarketDataError(
                "Missing Time Series (Daily) data.", context={"symbol": clean_symbol}
            )

        bars: list[OHLCVBar] = []
        for date_str, values in sorted(series.items()):
            ts = normalize_timestamp(date_str)
            if start_time is not None and ts < start_time.astimezone(UTC):
                continue
            if end_time is not None and ts > end_time.astimezone(UTC):
                continue
            bars.append(
                OHLCVBar(
                    symbol=clean_symbol,
                    timeframe=Timeframe.D1,
                    timestamp=ts,
                    open=float(values["1. open"]),
                    high=float(values["2. high"]),
                    low=float(values["3. low"]),
                    close=float(values["4. close"]),
                    volume=float(values["5. volume"]),
                )
            )
        return bars[-validated_limit:]

    def fetch_fx_rate(self, from_currency: str, to_currency: str) -> MarketQuote:
        """Fetch currency exchange rate via CURRENCY_EXCHANGE_RATE."""
        base = self._validate_symbol(from_currency).upper()
        quote = self._validate_symbol(to_currency).upper()
        payload = self._query("CURRENCY_EXCHANGE_RATE", from_currency=base, to_currency=quote)
        block = payload.get("Realtime Currency Exchange Rate")
        if not isinstance(block, dict):
            raise MarketDataError(
                "Missing Realtime Currency Exchange Rate block.",
                context={"pair": f"{base}/{quote}"},
            )
        rate = float(block["5. Exchange Rate"])
        bid = float(block["8. Bid Price"]) if block.get("8. Bid Price") else None
        ask = float(block["9. Ask Price"]) if block.get("9. Ask Price") else None
        spread = (
            round(ask - bid, 8) if (bid is not None and ask is not None and ask >= bid) else None
        )
        ts = normalize_timestamp(str(block["6. Last Refreshed"]))

        return MarketQuote(
            symbol=f"{base}/{quote}",
            asset_class=AssetClass.FOREX,
            last_price=rate,
            bid=bid,
            ask=ask,
            spread=spread,
            currency=quote,
            attribution=self._build_attribution("CURRENCY_EXCHANGE_RATE", ts),
        )

    def fetch_fundamentals(self, symbol: str) -> EquityFundamentals:
        """Fetch company overview (revenue, EPS, P/E, dividend yield) via OVERVIEW."""
        clean_symbol = self._validate_symbol(symbol).upper()
        data = self._query("OVERVIEW", symbol=clean_symbol)
        if not data.get("Symbol"):
            raise MarketDataError("Company overview not found.", context={"symbol": clean_symbol})

        def _opt_float(key: str) -> float | None:
            raw = data.get(key)
            if raw in (None, "", "None", "-"):
                return None
            return float(raw)

        div_yield = _opt_float("DividendYield")
        return EquityFundamentals(
            symbol=clean_symbol,
            company_name=str(data.get("Name", clean_symbol)),
            exchange=data.get("Exchange"),
            sector=data.get("Sector"),
            industry=data.get("Industry"),
            is_etf=str(data.get("AssetType", "")).upper() == "ETF",
            market_cap=_opt_float("MarketCapitalization"),
            revenue=_opt_float("RevenueTTM"),
            eps=_opt_float("EPS"),
            pe_ratio=_opt_float("PERatio"),
            dividend_yield_pct=round(div_yield * 100.0, 4) if div_yield is not None else None,
            corporate_actions_note=f"Ex-Dividend Date: {data.get('ExDividendDate', 'N/A')}",
            attribution=self._build_attribution(
                "OVERVIEW", datetime.now(tz=UTC), is_delayed_feed=True
            ),
        )

    def fetch_commodity(self, function: str, *, interval: str = "monthly") -> CommodityMetrics:
        """Fetch commodity spot series (WTI, BRENT, NATURAL_GAS, COPPER, WHEAT, CORN)."""
        fn = self._validate_symbol(function).upper()
        if fn not in _COMMODITY_CATALOG:
            raise MarketDataError(
                "Unsupported Alpha Vantage commodity function.",
                context={"function": fn, "supported": sorted(_COMMODITY_CATALOG.keys())},
            )
        payload = self._query(fn, interval=interval)
        rows = payload.get("data")
        if not isinstance(rows, list) or not rows:
            raise MarketDataError("Missing commodity data series.", context={"function": fn})

        latest = next((r for r in rows if r.get("value") not in (None, ".")), None)
        if latest is None:
            raise MarketDataError(
                "No valid numeric commodity observations.", context={"function": fn}
            )

        name, category, unit = _COMMODITY_CATALOG[fn]
        ts = normalize_timestamp(str(latest["date"]))
        return CommodityMetrics(
            symbol=fn,
            name=name,
            category=category,
            unit=unit,
            price=float(latest["value"]),
            attribution=self._build_attribution(fn, ts, is_delayed_feed=True),
        )

    def health_check(self) -> ProviderHealthStatus:
        return self._health_probe(
            "/query",
            params={
                "function": "CURRENCY_EXCHANGE_RATE",
                "from_currency": "USD",
                "to_currency": "EUR",
                "apikey": self._api_key,
            },
        )
