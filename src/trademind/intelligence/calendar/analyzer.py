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


_HIGH_SIGNIFICANCE_KEYWORDS = (
    "cpi",
    "ppi",
    "nfp",
    "nonfarm",
    "fomc",
    "interest rate",
    "rate decision",
    "gdp",
    "unemployment",
    "pce",
    "retail sales",
    "pmi",
)


def assess_event_impact(
    event: CalendarEventDetail,
    *,
    target_currency: str | None = None,
    target_asset: str | None = None,
    now: datetime | None = None,
) -> CalendarEventDetail:
    """Classify event impact (low/medium/high) with transparent reasoning and no causal claims."""
    ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
    sched = (
        event.scheduled_at_utc.astimezone(UTC)
        if event.scheduled_at_utc.tzinfo
        else event.scheduled_at_utc.replace(tzinfo=UTC)
    )
    hours_until = (sched - ref_now).total_seconds() / 3600.0
    title_low = event.title.lower()

    reasons: list[str] = [f"provider_importance={event.impact.value}"]
    score = (
        2 if event.impact == EventImpact.HIGH else 1 if event.impact == EventImpact.MEDIUM else 0
    )

    if any(kw in title_low for kw in _HIGH_SIGNIFICANCE_KEYWORDS):
        score = max(score, 2)
        reasons.append("historically_significant_macro_release")

    if target_currency and event.currency.upper() == target_currency.strip().upper():
        score += 1
        reasons.append(f"direct_currency_match({event.currency})")
    elif target_asset and event.currency.upper() in target_asset.upper():
        score += 1
        reasons.append(f"asset_currency_match({event.currency})")

    if 0 <= hours_until <= 4:
        reasons.append(f"imminent_release({hours_until:.1f}h)")
    elif hours_until < 0:
        reasons.append(f"released_or_past({abs(hours_until):.1f}h_ago)")
    else:
        reasons.append(f"upcoming({hours_until:.1f}h)")

    if event.surprise_value is not None and event.surprise_direction in ("positive", "negative"):
        score += 1
        reasons.append(
            f"actual_vs_forecast_{event.surprise_direction}({event.surprise_value:+.4g})"
        )

    if score >= 3:
        classified = EventImpact.HIGH
    elif score >= 1:
        classified = EventImpact.MEDIUM
    else:
        classified = EventImpact.LOW

    explanation = (
        f"Classified {classified.value.upper()} impact ({'; '.join(reasons)}). "
        "Note: macro releases increase volatility risk but do not guarantee a directional reaction."
    )
    return event.model_copy(
        update={
            "impact_classification": classified,
            "impact_explanation": explanation,
        }
    )


def build_economic_calendar_report(
    events: list[CalendarEventDetail],
    start: datetime,
    end: datetime,
    *,
    target_currency: str | None = None,
    target_asset: str | None = None,
    now: datetime | None = None,
) -> EconomicCalendarReport:
    """Enrich calendar events with surprise + impact analysis and build a structured report."""
    enriched = [
        assess_event_impact(
            analyze_event_surprise(e),
            target_currency=target_currency,
            target_asset=target_asset,
            now=now,
        )
        for e in sorted(events, key=lambda x: x.scheduled_at_utc)
    ]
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
