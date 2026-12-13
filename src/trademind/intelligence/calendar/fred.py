"""Federal Reserve FRED API adapter for macro economic series observations."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from trademind.core.exceptions import CalendarIntegrationError, MarketDataError
from trademind.core.models import EconomicEvent, EventImpact
from trademind.intelligence.calendar.schemas import CalendarEventDetail
from trademind.intelligence.market_data.base import BaseMarketDataAdapter, normalize_timestamp

FRED_SERIES_CATALOG: dict[str, tuple[str, EventImpact]] = {
    "FEDFUNDS": ("Effective Federal Funds Rate", EventImpact.HIGH),
    "DGS10": ("10-Year Treasury Constant Maturity Rate", EventImpact.HIGH),
    "CPIAUCSL": ("US Consumer Price Index (CPI)", EventImpact.HIGH),
    "PCEPI": ("Personal Consumption Expenditures Price Index", EventImpact.HIGH),
    "UNRATE": ("US Unemployment Rate", EventImpact.HIGH),
    "PAYEMS": ("US Total Nonfarm Payrolls", EventImpact.HIGH),
}


class FREDAdapter(BaseMarketDataAdapter):
    """Adapter for Federal Reserve Bank of St. Louis (FRED) /fred/series/observations."""

    provider_name = "fred"

    def __init__(
        self,
        *,
        base_url: str = "https://api.stlouisfed.org",
        api_key: str,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise CalendarIntegrationError("FRED API requires a 32-char lowercase api_key.")
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )

    def fetch_series(
        self,
        series_id: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 10,
    ) -> list[CalendarEventDetail]:
        """Fetch macro series observations from GET /fred/series/observations."""
        sid = self._validate_symbol(series_id).upper()
        params: dict[str, Any] = {
            "series_id": sid,
            "api_key": self._api_key,
            "file_type": "json",
            "sort_order": "desc",
            "limit": limit,
        }
        if start is not None:
            params["observation_start"] = start.date().isoformat()
        if end is not None:
            params["observation_end"] = end.date().isoformat()

        try:
            payload = self._request_json("GET", "/fred/series/observations", params=params)
        except MarketDataError as exc:
            raise CalendarIntegrationError(exc.message, context=exc.context) from exc

        obs = payload.get("observations", []) if isinstance(payload, dict) else []
        if not isinstance(obs, list):
            raise CalendarIntegrationError(
                "Unexpected FRED observations payload.", context={"series_id": sid}
            )

        title, impact = FRED_SERIES_CATALOG.get(sid, (f"FRED Series {sid}", EventImpact.MEDIUM))
        details: list[CalendarEventDetail] = []
        for idx, row in enumerate(obs):
            val = row.get("value")
            if val in (None, "."):
                continue
            prev_val = obs[idx + 1].get("value") if idx + 1 < len(obs) else None
            details.append(
                CalendarEventDetail(
                    id=f"fred-{sid}-{row['date']}",
                    title=title,
                    country="US",
                    currency="USD",
                    scheduled_at_utc=normalize_timestamp(str(row["date"])),
                    impact=impact,
                    previous=str(prev_val) if prev_val not in (None, ".") else None,
                    actual=str(val),
                    provider=self.provider_name,
                    source_url=f"https://fred.stlouisfed.org/series/{sid}",
                )
            )
        return details

    def fetch_events(self, start: datetime, end: datetime) -> list[EconomicEvent]:
        """CalendarProvider Protocol implementation returning FEDFUNDS & CPIAUCSL observations."""
        events: list[EconomicEvent] = []
        for sid in ("FEDFUNDS", "CPIAUCSL"):
            for detail in self.fetch_series(sid, start=start, end=end, limit=5):
                events.append(detail.to_economic_event())
        return events
