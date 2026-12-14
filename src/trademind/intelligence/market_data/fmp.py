"""Financial Modeling Prep (FMP) stable API adapter."""

from __future__ import annotations

from datetime import UTC, datetime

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


class FMPAdapter(BaseMarketDataAdapter):
    """Adapter for Financial Modeling Prep /stable/ endpoints."""

    provider_name = "fmp"

    def __init__(
        self,
        *,
        base_url: str = "https://financialmodelingprep.com/stable",
        api_key: str,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
        min_request_interval_seconds: float = 0.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise MarketDataError("FMP requires a non-empty API key.")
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
            headers["apikey"] = self._api_key
        return headers

    def fetch_quote(
        self, symbol: str, *, asset_class: AssetClass = AssetClass.EQUITY
    ) -> MarketQuote:
        """Fetch latest quote from GET /stable/quote."""
        clean_symbol = self._validate_symbol(symbol).upper()
        rows = self._request_json("GET", "/quote", params={"symbol": clean_symbol})
        if not isinstance(rows, list) or not rows:
            raise MarketDataError("FMP /quote returned no data.", context={"symbol": clean_symbol})
        row = rows[0]
        raw_ts = row.get("timestamp") or datetime.now(tz=UTC)
        ts = normalize_timestamp(raw_ts)
        return MarketQuote(
            symbol=clean_symbol,
            asset_class=asset_class,
            last_price=float(row["price"]),
            volume_24h=float(row["volume"]) if row.get("volume") is not None else None,
            change_pct_24h=(
                float(row["changePercentage"]) if row.get("changePercentage") is not None else None
            ),
            attribution=self._build_attribution("/stable/quote", ts),
        )

    def fetch_income_statement(self, symbol: str, *, period: str = "annual") -> EquityFundamentals:
        """Fetch latest income statement metrics from GET /stable/income-statement."""
        clean_symbol = self._validate_symbol(symbol).upper()
        rows = self._request_json(
            "GET",
            "/income-statement",
            params={"symbol": clean_symbol, "period": period, "limit": 1},
        )
        if not isinstance(rows, list) or not rows:
            raise MarketDataError(
                "FMP /income-statement returned no data.", context={"symbol": clean_symbol}
            )
        row = rows[0]
        ts = normalize_timestamp(str(row.get("date", datetime.now(tz=UTC).date().isoformat())))
        return EquityFundamentals(
            symbol=clean_symbol,
            company_name=clean_symbol,
            revenue=float(row["revenue"]) if row.get("revenue") is not None else None,
            eps=float(row["eps"]) if row.get("eps") is not None else None,
            attribution=self._build_attribution(
                "/stable/income-statement", ts, is_delayed_feed=True
            ),
        )

    def fetch_batch_commodities(self) -> list[CommodityMetrics]:
        """Fetch commodity quotes from GET /stable/batch-commodity-quotes."""
        rows = self._request_json("GET", "/batch-commodity-quotes")
        if not isinstance(rows, list):
            raise MarketDataError("Unexpected FMP /batch-commodity-quotes payload.")
        now = datetime.now(tz=UTC)
        results: list[CommodityMetrics] = []
        for row in rows:
            sym = str(row.get("symbol", "")).upper()
            price = row.get("price")
            if not sym or price is None or float(price) <= 0:
                continue
            name = str(row.get("name", sym))
            lower_name = name.lower()
            if any(k in lower_name for k in ("gold", "silver", "copper", "platinum")):
                category = CommodityCategory.METALS
            elif any(k in lower_name for k in ("oil", "gas", "brent", "wti")):
                category = CommodityCategory.ENERGY
            else:
                category = CommodityCategory.AGRICULTURE
            ts = normalize_timestamp(row["timestamp"]) if row.get("timestamp") else now
            results.append(
                CommodityMetrics(
                    symbol=sym,
                    name=name,
                    category=category,
                    unit="Contract Quote",
                    contract_code=sym,
                    price=float(price),
                    attribution=self._build_attribution("/stable/batch-commodity-quotes", ts),
                )
            )
        return results

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: Timeframe,
        limit: int = 100,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> list[OHLCVBar]:
        """Fetch historical daily OHLCV bars from GET /stable/historical-price-eod/full."""
        if timeframe != Timeframe.D1:
            raise MarketDataError(
                "FMPAdapter.fetch_ohlcv supports D1 daily bars.",
                context={"timeframe": timeframe.value},
            )
        clean_symbol = self._validate_symbol(symbol).upper()
        validated_limit = self._validate_limit(limit, min_val=1, max_val=5000)
        rows = self._request_json(
            "GET", "/historical-price-eod/full", params={"symbol": clean_symbol}
        )
        if not isinstance(rows, list) or not rows:
            raise MarketDataError(
                "FMP historical EOD returned no data.", context={"symbol": clean_symbol}
            )

        bars: list[OHLCVBar] = []
        for r in sorted(rows, key=lambda x: str(x["date"])):
            ts = normalize_timestamp(str(r["date"]))
            if start_time is not None and ts < start_time.astimezone(UTC):
                continue
            if end_time is not None and ts > end_time.astimezone(UTC):
                continue
            bars.append(
                OHLCVBar(
                    symbol=clean_symbol,
                    timeframe=Timeframe.D1,
                    timestamp=ts,
                    open=float(r["open"]),
                    high=float(r["high"]),
                    low=float(r["low"]),
                    close=float(r["close"]),
                    volume=float(r.get("volume", 0.0)),
                )
            )
        return bars[-validated_limit:]

    def health_check(self) -> ProviderHealthStatus:
        return self._health_probe("/quote", params={"symbol": "AAPL"})
