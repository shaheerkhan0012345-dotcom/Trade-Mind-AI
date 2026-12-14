# Data Quality & Normalization Guide

`MarketDataNormalizer` (`trademind.intelligence.market_data.normalizer`) standardizes
all incoming OHLCV bars into `NormalizedCandle` records (with `open_timestamp`,
`close_timestamp`, `retrieval_timestamp`, `currency`, `is_completed`, and `raw_symbol`)
and assigns a `DataQualityTier`:

- `FRESH_VERIFIED` (`quality_score == 1.0`): Chronological, valid OHLCV, no duplicates/gaps/outliers, within `max_candle_age_seconds`.
- `FRESH_PARTIAL` (`0.0 < quality_score < 1.0`): Fresh, but duplicates were removed, forming candles were excluded, gaps/outliers were flagged, or timestamps were re-sorted.
- `STALE`: Latest candle age exceeds `max_candle_age_seconds`.
- `MISSING` / `INVALID`: Empty or all bars failed OHLCV validation.

`MarketDataNormalizer` never silently repairs suspicious gaps or outliers; it emits explicit `issues` warnings, excludes forming/incomplete candles (`close_timestamp > now`), and refuses to mix bars from multiple providers without explicit reconciliation.

## Symbol Mapping & Fallback
- Use `map_symbol_for_provider(symbol, asset_class=..., provider=...)` in `trademind.intelligence.market_data.symbols` (rejects ambiguous symbols rather than guessing).
- Use `FallbackMarketDataClient` in `trademind.intelligence.market_data.fallback` to fail over across providers with explicit `selected_provider`, `fallback_used`, and `attempted_providers` attribution.


## News & Economic Calendar Freshness and Deduplication (Phase 13.2)

- **Timestamps**: `ProcessedNewsItem` and `CalendarEventDetail` separate `published_at` / `scheduled_at_utc` from `retrieved_at` (both normalized to UTC). Articles more than 15 minutes in the future are rejected; missing feed timestamps are flagged with `timestamp_missing=True` and `is_stale=True`.
- **Freshness**: `NewsProcessor.process(..., max_age_hours=72.0, filter_stale=False)` marks articles older than `max_age_hours` as `is_stale=True` and optionally filters them out.
- **Deduplication & Grouping**: `normalize_url()` strips `utm_*`, `fbclid`, and `gclid` tracking parameters. Exact URL/headline matches are deduplicated, while cross-provider near-duplicate headlines (Jaccard token similarity `>= 0.72`) are grouped under `duplicate_group_id` with `duplicate_count` and `duplicate_sources` updated.
- **Sentiment & Event Classification**: `FinancialEventType` classifies 16 financial event categories; `score_asset_sentiment()` evaluates asset-specific macro impact (e.g., hawkish rate hikes are scored bullish for USD forex pairs and bearish for BTC/equities/gold).
- **Missing Economic Values**: Pending `actual` or `forecast` values remain `None` (never converted to `0`) and are flagged `surprise_direction="pending"`.
