"""JSON-backed persistent storage and query layer for normalized news items."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from trademind.core.models import AssetClass, EventImpact
from trademind.intelligence.news.schemas import (
    FinancialEventType,
    NewsCategory,
    ProcessedNewsItem,
)


class NewsStore:
    """Persistent JSON store for ProcessedNewsItem records with duplicate prevention."""

    def __init__(self, path: str | Path = "data/news_store.json") -> None:
        self._path = Path(path)

    def load_all(self) -> list[ProcessedNewsItem]:
        """Load all persisted news items."""
        if not self._path.exists():
            return []
        raw = self._path.read_text(encoding="utf-8").strip()
        if not raw:
            return []
        data = json.loads(raw)
        if not isinstance(data, list):
            return []
        return [ProcessedNewsItem.model_validate(item) for item in data]

    def save_items(self, items: list[ProcessedNewsItem]) -> int:
        """Persist items, deduplicating by ID and normalized URL. Returns count added."""
        existing = self.load_all()
        seen_ids = {item.id for item in existing}
        seen_urls = {item.normalized_url or item.url for item in existing}

        added = 0
        for item in items:
            url_key = item.normalized_url or item.url
            if item.id in seen_ids or (url_key and url_key in seen_urls):
                continue
            existing.append(item)
            seen_ids.add(item.id)
            if url_key:
                seen_urls.add(url_key)
            added += 1

        existing.sort(key=lambda x: x.published_at, reverse=True)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = [item.model_dump(mode="json") for item in existing]
        self._path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return added

    def query(
        self,
        *,
        symbol: str | None = None,
        asset_class: AssetClass | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        category: NewsCategory | None = None,
        event_type: FinancialEventType | None = None,
        importance: EventImpact | None = None,
        recent_hours: float | None = None,
        include_stale: bool = True,
        now: datetime | None = None,
    ) -> list[ProcessedNewsItem]:
        """Query persisted news items by symbol, asset class, dates, category, or importance."""
        items = self.load_all()
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        cutoff = ref_now - timedelta(hours=recent_hours) if recent_hours is not None else None

        results: list[ProcessedNewsItem] = []
        clean_sym = symbol.strip().upper() if symbol else None
        for item in items:
            if not include_stale and item.is_stale:
                continue
            if clean_sym and clean_sym not in [a.upper() for a in item.extracted_assets]:
                continue
            if asset_class and asset_class not in item.market_classes:
                continue
            if start and item.published_at < start.astimezone(UTC):
                continue
            if end and item.published_at > end.astimezone(UTC):
                continue
            if cutoff and item.published_at < cutoff:
                continue
            if category and item.category != category:
                continue
            if event_type and item.event_type != event_type:
                continue
            if importance and item.importance != importance:
                continue
            results.append(item)
        return results
