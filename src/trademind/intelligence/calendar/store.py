"""JSON-backed persistent storage and query layer for economic calendar events."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from trademind.core.models import EventImpact
from trademind.intelligence.calendar.schemas import CalendarEventDetail


class CalendarStore:
    """Persistent JSON store for CalendarEventDetail records with duplicate prevention."""

    def __init__(self, path: str | Path = "data/calendar_store.json") -> None:
        self._path = Path(path)

    def load_all(self) -> list[CalendarEventDetail]:
        """Load all persisted calendar events."""
        if not self._path.exists():
            return []
        raw = self._path.read_text(encoding="utf-8").strip()
        if not raw:
            return []
        data = json.loads(raw)
        if not isinstance(data, list):
            return []
        return [CalendarEventDetail.model_validate(item) for item in data]

    @staticmethod
    def _event_key(ev: CalendarEventDetail) -> tuple[str, str, str]:
        return (ev.title.strip().lower(), ev.scheduled_at_utc.isoformat(), ev.currency.upper())

    def save_events(self, events: list[CalendarEventDetail]) -> int:
        """Persist events, deduplicating by ID and (title, timestamp, currency)."""
        existing = self.load_all()
        seen_ids = {ev.id for ev in existing}
        seen_keys = {self._event_key(ev) for ev in existing}

        added = 0
        for ev in events:
            key = self._event_key(ev)
            if ev.id in seen_ids or key in seen_keys:
                continue
            existing.append(ev)
            seen_ids.add(ev.id)
            seen_keys.add(key)
            added += 1

        existing.sort(key=lambda x: x.scheduled_at_utc)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = [ev.model_dump(mode="json") for ev in existing]
        self._path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return added

    def query(
        self,
        *,
        currency: str | None = None,
        country: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        impact: EventImpact | None = None,
        recent_hours: float | None = None,
        now: datetime | None = None,
    ) -> list[CalendarEventDetail]:
        """Query persisted economic calendar events."""
        events = self.load_all()
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        cutoff = ref_now - timedelta(hours=recent_hours) if recent_hours is not None else None

        results: list[CalendarEventDetail] = []
        clean_ccy = currency.strip().upper() if currency else None
        clean_country = country.strip().upper() if country else None
        for ev in events:
            if clean_ccy and ev.currency.upper() != clean_ccy:
                continue
            if clean_country and ev.country.upper() != clean_country:
                continue
            if start and ev.scheduled_at_utc < start.astimezone(UTC):
                continue
            if end and ev.scheduled_at_utc > end.astimezone(UTC):
                continue
            if cutoff and ev.scheduled_at_utc < cutoff:
                continue
            eff_impact = ev.impact_classification or ev.impact
            if impact and eff_impact != impact:
                continue
            results.append(ev)
        return results
