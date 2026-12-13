"""Economic calendar surprise analysis and report builder."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from trademind.core.models import EventImpact
from trademind.intelligence.calendar.schemas import (
    CalendarEventDetail,
    EconomicCalendarReport,
)

_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _parse_numeric(raw: str | None) -> float | None:
    if raw is None:
        return None
    cleaned = raw.strip().upper().replace(",", "")
    match = _NUM_RE.search(cleaned)
    if not match:
        return None
    val = float(match.group(0))
    if cleaned.endswith("K"):
        val *= 1_000.0
    elif cleaned.endswith("M"):
        val *= 1_000_000.0
    elif cleaned.endswith("B"):
        val *= 1_000_000_000.0
    return val


def analyze_event_surprise(event: CalendarEventDetail) -> CalendarEventDetail:
    """Compute surprise (actual - forecast) when both numeric values are available."""
    actual_num = _parse_numeric(event.actual)
    forecast_num = _parse_numeric(event.forecast)

    if actual_num is None:
        return event.model_copy(
            update={
                "surprise_value": None,
                "surprise_direction": "pending",
                "surprise_note": "Actual value not yet released.",
            }
        )
    if forecast_num is None:
        return event.model_copy(
            update={
                "surprise_value": None,
                "surprise_direction": "pending",
                "surprise_note": f"Actual={event.actual}; consensus forecast unavailable.",
            }
        )

    diff = round(actual_num - forecast_num, 6)
    if diff > 0:
        direction = "positive"
        note = f"Beat forecast by +{diff} ({event.actual} vs {event.forecast} est)."
    elif diff < 0:
        direction = "negative"
        note = f"Missed forecast by {diff} ({event.actual} vs {event.forecast} est)."
    else:
        direction = "inline"
        note = f"Matched forecast ({event.actual})."

    return event.model_copy(
        update={
            "surprise_value": diff,
            "surprise_direction": direction,
            "surprise_note": note,
        }
    )


def build_economic_calendar_report(
    events: list[CalendarEventDetail],
    start: datetime,
    end: datetime,
) -> EconomicCalendarReport:
    """Enrich calendar events with surprise analysis and build a structured report."""
    enriched = [analyze_event_surprise(e) for e in sorted(events, key=lambda x: x.scheduled_at_utc)]
    high_count = sum(1 for e in enriched if e.impact == EventImpact.HIGH)
    citations = sorted(
        {f"{e.provider}: {e.source_url}" if e.source_url else e.provider for e in enriched}
    )
    limitations: list[str] = []
    if not enriched:
        limitations.append("No economic calendar events returned for the requested window.")
    pending_count = sum(1 for e in enriched if e.surprise_direction == "pending")
    if pending_count:
        limitations.append(
            f"{pending_count} event(s) do not yet have released actual/forecast pairs."
        )

    return EconomicCalendarReport(
        generated_at=datetime.now(tz=UTC),
        start=start,
        end=end,
        events=enriched,
        high_impact_count=high_count,
        citations=citations,
        data_limitations=limitations,
    )
