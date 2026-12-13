"""AI news analysis and structured briefing generators."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from trademind.core.models import EventImpact
from trademind.intelligence.news.schemas import (
    NewsAnalysisReport,
    NewsBriefing,
    ProcessedNewsItem,
    SentimentLabel,
    SourceCredibilityTier,
)


def build_news_analysis(item: ProcessedNewsItem) -> NewsAnalysisReport:
    """Build a structured 16-field NewsAnalysisReport distinguishing facts vs claims."""
    verified_facts: list[str] = []
    unverified_claims: list[str] = []

    fact_prefix = (
        f"Published by {item.publisher} ({item.credibility_tier.value}) at "
        f"{item.published_at.isoformat()}."
    )
    if item.credibility_tier in (
        SourceCredibilityTier.TIER_1_OFFICIAL,
        SourceCredibilityTier.TIER_1_WIRE,
    ):
        verified_facts.append(fact_prefix)
        if item.summary:
            verified_facts.append(f"Reported statement: {item.summary[:220]}")
    else:
        verified_facts.append(
            f"Headline logged from {item.publisher} at {item.published_at.isoformat()}."
        )
        unverified_claims.append(
            "Secondary/aggregator source: treat claims as unverified until confirmed "
            "by primary filings or Tier-1 wires."
        )

    if item.is_delayed:
        unverified_claims.append(
            "Feed is marked DELAYED (e.g., developer tier); do not treat as live breaking data."
        )

    bullish: list[str] = []
    bearish: list[str] = []
    neutral: list[str] = [
        "Price reaction depends on whether the catalyst surprises existing market consensus.",
        "Sentiment classification is probabilistic and never guarantees "
        "directional follow-through.",
    ]

    assets_label = ", ".join(item.extracted_assets) or "related markets"
    if item.sentiment_label in (SentimentLabel.BULLISH, SentimentLabel.MIXED):
        bullish.append(f"Positive catalyst tone ({item.sentiment_score:+.2f}) for {assets_label}.")
    if item.sentiment_label in (SentimentLabel.BEARISH, SentimentLabel.MIXED):
        bearish.append(f"Negative catalyst tone ({item.sentiment_score:+.2f}) for {assets_label}.")
    if item.sentiment_label == SentimentLabel.NEUTRAL:
        neutral.append("No strong directional lexicon bias detected in headline/summary.")

    vol_risks = [
        f"Importance={item.importance.value}: expect spread widening and intraday whipsaws."
        if item.importance == EventImpact.HIGH
        else f"Importance={item.importance.value}: moderate-to-low volatility impact expected."
    ]

    return NewsAnalysisReport(
        headline=item.headline,
        publisher=item.publisher,
        original_url=item.url,
        publication_time=item.published_at,
        event_time=item.event_time,
        affected_assets=item.extracted_assets,
        verified_facts=verified_facts,
        unverified_claims=unverified_claims,
        bullish_implications=bullish,
        bearish_implications=bearish,
        neutral_considerations=neutral,
        expected_volatility_risks=vol_risks,
        short_term_implications=(
            "Intraday liquidity/volatility repricing as market participants digest the headline."
        ),
        medium_term_implications=(
            "Monitor follow-through across subsequent sessions and related sector/macro assets."
        ),
        long_term_implications=(
            "Assess whether the event alters structural fundamentals, policy path, or earnings."
        ),
        observed_price_reaction=item.correlation_note,
    )


class NewsBriefingGenerator:
    """Generates Daily, Breaking, Asset-Specific, and Impact briefings with citations."""

    def _build_briefing(
        self,
        briefing_type: str,
        items: list[ProcessedNewsItem],
        *,
        now: datetime | None = None,
    ) -> NewsBriefing:
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        reports = [build_news_analysis(it) for it in items]
        citations = [
            f"{it.publisher} ({it.published_at.date().isoformat()}): {it.url}" for it in items
        ]
        limitations: list[str] = []
        if not items:
            limitations.append(
                "No matching news items available; never substituting stale or fabricated news."
            )
        delayed_count = sum(1 for it in items if it.is_delayed)
        if delayed_count:
            limitations.append(
                f"{delayed_count} item(s) originate from delayed feeds and are not real-time."
            )

        return NewsBriefing(
            briefing_type=briefing_type,
            generated_at=ref_now,
            items=reports,
            citations=citations,
            data_limitations=limitations,
        )

    def daily_briefing(
        self, items: list[ProcessedNewsItem], *, now: datetime | None = None, max_items: int = 15
    ) -> NewsBriefing:
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        cutoff = ref_now - timedelta(hours=24)
        recent = [it for it in items if it.published_at >= cutoff][:max_items]
        return self._build_briefing("daily_news_briefing", recent, now=ref_now)

    def breaking_news_briefing(
        self, items: list[ProcessedNewsItem], *, now: datetime | None = None
    ) -> NewsBriefing:
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        cutoff = ref_now - timedelta(hours=4)
        breaking = [
            it
            for it in items
            if it.published_at >= cutoff and it.importance == EventImpact.HIGH and not it.is_delayed
        ]
        return self._build_briefing("breaking_news_briefing", breaking, now=ref_now)

    def asset_news_report(
        self, symbol: str, items: list[ProcessedNewsItem], *, now: datetime | None = None
    ) -> NewsBriefing:
        clean_sym = symbol.strip().upper()
        matched = [it for it in items if clean_sym in it.extracted_assets]
        return self._build_briefing(f"asset_news_report:{clean_sym}", matched, now=now)

    def news_impact_report(
        self, items: list[ProcessedNewsItem], *, now: datetime | None = None
    ) -> NewsBriefing:
        high_med = [it for it in items if it.importance in (EventImpact.HIGH, EventImpact.MEDIUM)]
        return self._build_briefing("news_impact_report", high_med, now=now)
