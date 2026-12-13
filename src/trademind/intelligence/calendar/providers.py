"""Economic calendar provider adapters (Finnhub, FMP, Trading Economics)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from trademind.core.exceptions import CalendarIntegrationError, MarketDataError
from trademind.core.models import EconomicEvent, EventImpact
from trademind.intelligence.calendar.schemas import CalendarEventDetail
from trademind.intelligence.market_data.base import BaseMarketDataAdapter, normalize_timestamp

_COUNTRY_CURRENCY: dict[str, str] = {
    "US": "USD",
    "UNITED STATES": "USD",
    "EU": "EUR",
    "EA": "EUR",
    "EURO AREA": "EUR",
    "UK": "GBP",
    "GB": "GBP",
    "UNITED KINGDOM": "GBP",
    "JP": "JPY",
    "JAPAN": "JPY",
    "CH": "CHF",
    "CA": "CAD",
    "AU": "AUD",
    "NZ": "NZD",
}


def _map_impact(raw: str | int | None) -> EventImpact:
    if isinstance(raw, int):
        if raw >= 3:
            return EventImpact.HIGH
        return EventImpact.MEDIUM if raw == 2 else EventImpact.LOW
    s = str(raw or "").strip().lower()
    if s in ("high", "3", "red"):
        return EventImpact.HIGH
    if s in ("medium", "moderate", "2", "orange"):
        return EventImpact.MEDIUM
    return EventImpact.LOW


def _infer_currency(country: str, explicit_currency: str | None = None) -> str:
    if explicit_currency and explicit_currency.strip():
        return explicit_currency.strip().upper()
    return _COUNTRY_CURRENCY.get(country.strip().upper(), "USD")


class _BaseCalendarHTTPAdapter(BaseMarketDataAdapter):
    def _calendar_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        try:
            return self._request_json("GET", path, params=params, headers=headers)
        except MarketDataError as exc:
            raise CalendarIntegrationError(exc.message, context=exc.context) from exc


class FinnhubCalendarAdapter(_BaseCalendarHTTPAdapter):
    """Finnhub /calendar/economic adapter."""

    provider_name = "finnhub_calendar"

    def __init__(
        self,
        *,
        base_url: str = "https://finnhub.io/api/v1",
        api_key: str,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise CalendarIntegrationError("Finnhub calendar requires a non-empty API key.")
        super().__init__(
            base_url=base_url, api_key=api_key, timeout_seconds=timeout_seconds, transport=transport
        )

    def _default_headers(self) -> dict[str, str]:
        headers = super()._default_headers()
        if self._api_key:
            headers["X-Finnhub-Token"] = self._api_key
        return headers

    def fetch_details(self, start: datetime, end: datetime) -> list[CalendarEventDetail]:
        payload = self._calendar_json(
            "/calendar/economic",
            params={"from": start.date().isoformat(), "to": end.date().isoformat()},
        )
        rows = payload.get("economicCalendar", []) if isinstance(payload, dict) else []
        if not isinstance(rows, list):
            raise CalendarIntegrationError("Unexpected Finnhub /calendar/economic payload.")
        events: list[CalendarEventDetail] = []
        for idx, row in enumerate(rows):
            country = str(row.get("country", "US"))
            events.append(
                CalendarEventDetail(
                    id=f"fh-{idx}-{row.get('event', '')}",
                    title=str(row.get("event", "Economic Event")),
                    country=country,
                    currency=_infer_currency(country, row.get("unit")),
                    scheduled_at_utc=normalize_timestamp(str(row["time"])),
                    impact=_map_impact(row.get("impact")),
                    previous=str(row["prev"]) if row.get("prev") is not None else None,
                    forecast=str(row["estimate"]) if row.get("estimate") is not None else None,
                    actual=str(row["actual"]) if row.get("actual") is not None else None,
                    provider=self.provider_name,
                )
            )
        return events

    def fetch_events(self, start: datetime, end: datetime) -> list[EconomicEvent]:
        return [e.to_economic_event() for e in self.fetch_details(start, end)]


class FMPCalendarAdapter(_BaseCalendarHTTPAdapter):
    """Financial Modeling Prep /stable/economic-calendar adapter."""

    provider_name = "fmp_calendar"

    def __init__(
        self,
        *,
        base_url: str = "https://financialmodelingprep.com/stable",
        api_key: str,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise CalendarIntegrationError("FMP calendar requires a non-empty API key.")
        super().__init__(
            base_url=base_url, api_key=api_key, timeout_seconds=timeout_seconds, transport=transport
        )

    def _default_headers(self) -> dict[str, str]:
        headers = super()._default_headers()
        if self._api_key:
            headers["apikey"] = self._api_key
        return headers

    def fetch_details(self, start: datetime, end: datetime) -> list[CalendarEventDetail]:
        rows = self._calendar_json(
            "/economic-calendar",
            params={"from": start.date().isoformat(), "to": end.date().isoformat()},
        )
        if not isinstance(rows, list):
            raise CalendarIntegrationError("Unexpected FMP /stable/economic-calendar payload.")
        events: list[CalendarEventDetail] = []
        for idx, row in enumerate(rows):
            country = str(row.get("country", "US"))
            events.append(
                CalendarEventDetail(
                    id=f"fmp-{idx}-{row.get('event', '')}",
                    title=str(row.get("event", "Economic Event")),
                    country=country,
                    currency=_infer_currency(country, row.get("currency")),
                    scheduled_at_utc=normalize_timestamp(str(row["date"])),
                    impact=_map_impact(row.get("impact")),
                    previous=str(row["previous"]) if row.get("previous") is not None else None,
                    forecast=str(row["estimate"]) if row.get("estimate") is not None else None,
                    actual=str(row["actual"]) if row.get("actual") is not None else None,
                    provider=self.provider_name,
                )
            )
        return events

    def fetch_events(self, start: datetime, end: datetime) -> list[EconomicEvent]:
        return [e.to_economic_event() for e in self.fetch_details(start, end)]


class TradingEconomicsCalendarAdapter(_BaseCalendarHTTPAdapter):
    """Trading Economics /calendar adapter."""

    provider_name = "tradingeconomics"

    def __init__(
        self,
        *,
        base_url: str = "https://api.tradingeconomics.com",
        api_key: str,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise CalendarIntegrationError("Trading Economics requires an API key.")
        super().__init__(
            base_url=base_url, api_key=api_key, timeout_seconds=timeout_seconds, transport=transport
        )

    def _default_headers(self) -> dict[str, str]:
        headers = super()._default_headers()
        if self._api_key:
            headers["Authorization"] = self._api_key
        return headers

    def fetch_details(self, start: datetime, end: datetime) -> list[CalendarEventDetail]:
        rows = self._calendar_json(
            f"/calendar/country/all/{start.date().isoformat()}/{end.date().isoformat()}"
        )
        if not isinstance(rows, list):
            raise CalendarIntegrationError("Unexpected Trading Economics /calendar payload.")
        events: list[CalendarEventDetail] = []
        for row in rows:
            country = str(row.get("Country", "United States"))
            events.append(
                CalendarEventDetail(
                    id=str(row.get("CalendarId", row.get("Event", ""))),
                    title=str(row.get("Event", "Economic Event")),
                    country=country,
                    currency=_infer_currency(country, row.get("Currency")),
                    scheduled_at_utc=normalize_timestamp(str(row["Date"])),
                    impact=_map_impact(row.get("Importance")),
                    previous=str(row["Previous"]) if row.get("Previous") is not None else None,
                    forecast=str(row["Forecast"]) if row.get("Forecast") is not None else None,
                    actual=str(row["Actual"]) if row.get("Actual") is not None else None,
                    provider=self.provider_name,
                    source_url=row.get("URL"),
                )
            )
        return events

    def fetch_events(self, start: datetime, end: datetime) -> list[EconomicEvent]:
        return [e.to_economic_event() for e in self.fetch_details(start, end)]
