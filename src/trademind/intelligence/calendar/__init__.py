"""Layer 2: Economic calendar providers, surprise analysis, and reports."""

from trademind.intelligence.calendar.analyzer import (
    analyze_event_surprise,
    build_economic_calendar_report,
)
from trademind.intelligence.calendar.fred import FRED_SERIES_CATALOG, FREDAdapter
from trademind.intelligence.calendar.providers import (
    FinnhubCalendarAdapter,
    FMPCalendarAdapter,
    TradingEconomicsCalendarAdapter,
)
from trademind.intelligence.calendar.schemas import (
    CalendarEventDetail,
    EconomicCalendarReport,
)

__all__ = [
    "FRED_SERIES_CATALOG",
    "CalendarEventDetail",
    "EconomicCalendarReport",
    "FMPCalendarAdapter",
    "FREDAdapter",
    "FinnhubCalendarAdapter",
    "TradingEconomicsCalendarAdapter",
    "analyze_event_surprise",
    "build_economic_calendar_report",
]
