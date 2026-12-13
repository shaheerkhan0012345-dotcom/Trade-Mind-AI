"""14-step financial news processing pipeline."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta

from trademind.core.models import AssetClass, EventImpact, OHLCVBar
from trademind.intelligence.news.schemas import (
    NewsCategory,
    ProcessedNewsItem,
    RawNewsArticle,
    SentimentLabel,
    SourceCredibilityTier,
)

_OFFICIAL_PUBLISHERS = frozenset(
    {"federal reserve", "european central bank", "ecb", "u.s. sec", "sec", "cftc", "finra", "bis"}
)
_WIRE_PUBLISHERS = frozenset(
    {"reuters", "bloomberg", "dow jones", "financial times", "wsj", "wall street journal"}
)
_TIER2_PUBLISHERS = frozenset(
    {
        "cnbc",
        "marketwatch",
        "barron's",
        "coindesk",
        "cointelegraph",
        "investing.com",
        "yahoo finance",
    }
)

_CRYPTO_KEYWORDS = {
    "bitcoin",
    "btc",
    "ethereum",
    "eth",
    "crypto",
    "stablecoin",
    "usdt",
    "usdc",
    "etf",
    "token unlock",
    "blockchain",
    "defi",
    "binance",
    "coinbase",
    "solana",
    "sol",
}
_FOREX_MACRO_KEYWORDS = {
    "federal reserve",
    "fomc",
    "ecb",
    "bank of england",
    "interest rate",
    "rate cut",
    "rate hike",
    "cpi",
    "ppi",
    "nfp",
    "nonfarm",
    "gdp",
    "pmi",
    "employment",
    "inflation",
    "forex",
    "usd",
    "eur",
    "jpy",
    "gbp",
    "geopolitical",
    "tariff",
}
_COMMODITY_KEYWORDS = {
    "crude oil",
    "wti",
    "brent",
    "opec",
    "natural gas",
    "gold",
    "silver",
    "copper",
    "wheat",
    "corn",
    "inventory",
    "inventories",
    "eia",
    "supply disruption",
}
_STOCK_KEYWORDS = {
    "earnings",
    "eps",
    "revenue",
    "guidance",
    "merger",
    "acquisition",
    "dividend",
    "ceo",
    "cfo",
    "sec filing",
    "8-k",
    "10-k",
    "investigation",
    "antitrust",
    "ipo",
}

_BULLISH_WORDS = {
    "surge",
    "beat",
    "beats",
    "rally",
    "approval",
    "approved",
    "cut rates",
    "dovish",
    "inflow",
    "inflows",
    "upgrade",
    "growth",
    "record high",
    "partnership",
    "stimulus",
}
_BEARISH_WORDS = {
    "crash",
    "miss",
    "misses",
    "plunge",
    "hack",
    "exploit",
    "lawsuit",
    "investigation",
    "hawkish",
    "rate hike",
    "downgrade",
    "bankruptcy",
    "default",
    "outflow",
    "sanction",
    "disruption",
    "recession",
    "inflation spike",
}

_TICKER_RE = re.compile(r"\b([A-Z]{2,5})\b")
_STOP_WORDS = frozenset(
    {
        "THE",
        "AND",
        "FOR",
        "WITH",
        "FROM",
        "THIS",
        "THAT",
        "INTO",
        "OVER",
        "NEWS",
        "FED",
        "SEC",
        "ECB",
        "CPI",
        "PPI",
        "NFP",
        "GDP",
        "PMI",
        "ETF",
        "USD",
        "EUR",
        "GBP",
        "JPY",
        "CEO",
        "CFO",
        "IPO",
        "FOMC",
        "OPEC",
        "US",
        "UK",
        "EU",
        "AI",
    }
)


def classify_credibility(publisher: str) -> SourceCredibilityTier:
    low = publisher.strip().lower()
    if any(p in low for p in _OFFICIAL_PUBLISHERS):
        return SourceCredibilityTier.TIER_1_OFFICIAL
    if any(p in low for p in _WIRE_PUBLISHERS):
        return SourceCredibilityTier.TIER_1_WIRE
    if any(p in low for p in _TIER2_PUBLISHERS):
        return SourceCredibilityTier.TIER_2_FINANCIAL
    return SourceCredibilityTier.TIER_3_GENERAL if low else SourceCredibilityTier.UNKNOWN


def _categorize_and_markets(text_lower: str, raw_cat: str) -> tuple[NewsCategory, list[AssetClass]]:
    markets: set[AssetClass] = set()
    if any(k in text_lower for k in _CRYPTO_KEYWORDS) or raw_cat == "crypto":
        markets.add(AssetClass.CRYPTO)
        cat = NewsCategory.CRYPTO
    elif any(k in text_lower for k in _COMMODITY_KEYWORDS):
        markets.add(AssetClass.COMMODITY)
        cat = NewsCategory.COMMODITIES
    elif any(k in text_lower for k in _FOREX_MACRO_KEYWORDS) or raw_cat == "forex":
        markets.add(AssetClass.FOREX)
        markets.add(AssetClass.INDEX)
        cat = NewsCategory.FOREX_MACRO
    elif any(k in text_lower for k in _STOCK_KEYWORDS) or raw_cat in ("company", "merger"):
        markets.add(AssetClass.EQUITY)
        cat = NewsCategory.STOCKS
    elif "sec" in text_lower or "cftc" in text_lower or "regulation" in text_lower:
        markets.add(AssetClass.EQUITY)
        cat = NewsCategory.REGULATORY
    else:
        cat = NewsCategory.GENERAL

    if not markets:
        markets.add(AssetClass.INDEX)
    return cat, sorted(markets, key=lambda m: m.value)


def _score_sentiment(text_lower: str) -> tuple[SentimentLabel, float]:
    pos = sum(1 for w in _BULLISH_WORDS if w in text_lower)
    neg = sum(1 for w in _BEARISH_WORDS if w in text_lower)
    total = pos + neg
    if total == 0:
        return SentimentLabel.NEUTRAL, 0.0
    score = round((pos - neg) / max(total, 1), 4)
    if pos > 0 and neg > 0 and abs(score) < 0.25:
        return SentimentLabel.MIXED, score
    if score > 0.15:
        return SentimentLabel.BULLISH, score
    if score < -0.15:
        return SentimentLabel.BEARISH, score
    return SentimentLabel.NEUTRAL, score


def _assess_importance(
    tier: SourceCredibilityTier, text_lower: str, abs_sentiment: float
) -> EventImpact:
    if tier == SourceCredibilityTier.TIER_1_OFFICIAL:
        return EventImpact.HIGH
    high_triggers = ("fomc", "cpi", "nfp", "rate decision", "opec", "sec ", "etf", "hack", "merger")
    if any(t in text_lower for t in high_triggers):
        return EventImpact.HIGH
    if tier == SourceCredibilityTier.TIER_1_WIRE or abs_sentiment >= 0.5:
        return EventImpact.MEDIUM
    return EventImpact.LOW


def _compute_price_reaction(published_at: datetime, bars: list[OHLCVBar] | None) -> str:
    if not bars:
        return "Observed price reaction unavailable (no OHLCV series provided)."
    ordered = sorted(bars, key=lambda b: b.timestamp)
    before = [b for b in ordered if b.timestamp <= published_at]
    after = [b for b in ordered if b.timestamp > published_at]
    if not before or not after:
        return "Observed price reaction unavailable (bars do not span publication timestamp)."
    ref_close = before[-1].close
    post_close = after[-1].close
    pct = ((post_close - ref_close) / ref_close) * 100.0
    return (
        f"Observed move from {ref_close:.4f} to {post_close:.4f} "
        f"({pct:+.2f}%) over {len(after)} bar(s)."
    )


_INJECTION_RE = re.compile(
    r"(?i)(ignore\s+(all\s+)?previous\s+instructions|system\s*:|assistant\s*:|<\s*/?\s*system\s*>)"
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def sanitize_untrusted_text(text: str) -> str:
    """Strip HTML/control characters and neutralize prompt-injection patterns."""
    no_ctrl = "".join(ch for ch in text if ch >= " " or ch in ("\n", "\t"))
    no_html = _HTML_TAG_RE.sub(" ", no_ctrl)
    cleaned = _INJECTION_RE.sub("[UNTRUSTED_TEXT_REDACTED]", no_html)
    return " ".join(cleaned.split())


class NewsProcessor:
    """14-step normalization, deduplication, classification, and correlation pipeline."""

    def process(
        self,
        articles: list[RawNewsArticle],
        *,
        now: datetime | None = None,
        bars_by_symbol: dict[str, list[OHLCVBar]] | None = None,
    ) -> list[ProcessedNewsItem]:
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        seen_keys: dict[str, str] = {}
        processed: list[ProcessedNewsItem] = []

        for art in articles:
            headline = sanitize_untrusted_text(art.headline)
            safe_summary = sanitize_untrusted_text(art.summary)
            if not headline or not art.url.strip():
                continue

            pub_ts = (
                art.published_at.astimezone(UTC)
                if art.published_at.tzinfo
                else art.published_at.replace(tzinfo=UTC)
            )
            # Reject invalid timestamps > 15 minutes in the future
            if pub_ts > ref_now + timedelta(minutes=15):
                continue

            dedup_key = re.sub(r"[^a-z0-9]", "", headline.lower())[:80]
            group_id = hashlib.sha256(dedup_key.encode("utf-8")).hexdigest()[:12]
            if dedup_key in seen_keys:
                continue
            seen_keys[dedup_key] = group_id

            combined_text = f"{headline} {safe_summary}".strip()
            text_lower = combined_text.lower()

            tier = classify_credibility(art.publisher)
            category, markets = _categorize_and_markets(text_lower, art.raw_category)
            sentiment_label, sentiment_score = _score_sentiment(text_lower)
            importance = _assess_importance(tier, text_lower, abs(sentiment_score))

            extracted = list(dict.fromkeys(art.raw_symbols))
            for tok in _TICKER_RE.findall(headline):
                if tok not in _STOP_WORDS and tok not in extracted:
                    extracted.append(tok)
            for name, ticker in (
                ("bitcoin", "BTC"),
                ("ethereum", "ETH"),
                ("gold", "GC"),
                ("crude oil", "CL"),
            ):
                if name in text_lower and ticker not in extracted:
                    extracted.append(ticker)

            impact_note = (
                f"{importance.value.upper()} {category.value} catalyst "
                f"({sentiment_label.value}, score={sentiment_score:+.2f}); "
                "sentiment is not a guaranteed price outcome."
            )

            # Match bars if any extracted asset has OHLCV data
            matched_bars: list[OHLCVBar] | None = None
            if bars_by_symbol:
                for sym in extracted:
                    if sym in bars_by_symbol:
                        matched_bars = bars_by_symbol[sym]
                        break
            corr_note = _compute_price_reaction(pub_ts, matched_bars)

            processed.append(
                ProcessedNewsItem(
                    id=art.external_id or group_id,
                    headline=headline,
                    publisher=art.publisher,
                    url=art.url,
                    published_at=pub_ts,
                    event_time=art.event_time,
                    duplicate_group_id=group_id,
                    credibility_tier=tier,
                    extracted_assets=extracted[:10],
                    market_classes=markets,
                    category=category,
                    sentiment_label=sentiment_label,
                    sentiment_score=sentiment_score,
                    importance=importance,
                    potential_impact=impact_note,
                    correlation_note=corr_note,
                    is_delayed=art.is_delayed,
                    summary=safe_summary,
                )
            )

        return sorted(processed, key=lambda x: x.published_at, reverse=True)
