"""Schemas for Economic Calendar events, surprise analysis, and reports."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from trademind.core.models import EconomicEvent, EventImpact


class CalendarEventDetail(BaseModel):
    """Enriched economic calendar event with timezone, retrieval time, and impact analysis."""

    id: str
    title: str
    country: str
    currency: str
    scheduled_at_utc: datetime
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(tz=UTC))
    original_timezone: str = "UTC"
    impact: EventImpact
    event_category: str = "macro"
    impact_classification: EventImpact | None = None
    impact_explanation: str = ""
    previous: str | None = None
    forecast: str | None = None
    actual: str | None = None
    surprise_value: float | None = None
    surprise_direction: str = "pending"  # "positive" | "negative" | "inline" | "pending"
    surprise_note: str = ""
    provider: str = "unknown"
    source_url: str | None = None
    is_stale: bool = False

    def to_economic_event(self) -> EconomicEvent:
        """Convert to core Layer 2 EconomicEvent contract."""
        return EconomicEvent(
            id=self.id,
            title=self.title,
            country=self.country,
            currency=self.currency,
            scheduled_at=self.scheduled_at_utc,
            impact=self.impact,
            actual=self.actual,
            forecast=self.forecast,
            previous=self.previous,
        )


class EconomicCalendarReport(BaseModel):
    """Structured economic calendar report across a date window."""

    generated_at: datetime
    start: datetime
    end: datetime
    events: list[CalendarEventDetail] = Field(default_factory=list)
    high_impact_count: int = 0
    citations: list[str] = Field(default_factory=list)
    data_limitations: list[str] = Field(default_factory=list)
