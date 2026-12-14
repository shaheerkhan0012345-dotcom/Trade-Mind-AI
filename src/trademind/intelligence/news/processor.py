"""14-step financial news processing pipeline."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from trademind.core.models import AssetClass, EventImpact, OHLCVBar
from trademind.intelligence.news.schemas import (
    FinancialEventType,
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


_TRACKING_PARAMS = frozenset(
    {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid"}
)


def normalize_url(url: str) -> str:
    """Normalize article URL by lowercasing host/scheme and stripping tracking params."""
    raw = url.strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    clean_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            urlencode(sorted(clean_query)),
            "",
        )
    )


def classify_financial_event(text_lower: str) -> FinancialEventType:
    """Classify headline/summary text into a granular FinancialEventType."""
    rules: list[tuple[FinancialEventType, tuple[str, ...]]] = [
        (
            FinancialEventType.CRYPTO_SECURITY_INCIDENT,
            ("hack", "exploit", "breach", "stolen", "drain"),
        ),
        (
            FinancialEventType.ETF_DEVELOPMENTS,
            ("etf", "spot bitcoin", "spot eth", "etf inflow", "etf outflow"),
        ),
        (
            FinancialEventType.CRYPTO_ADOPTION,
            ("adoption", "institutional", "treasury reserve", "legal tender"),
        ),
        (
            FinancialEventType.EXCHANGE_ANNOUNCEMENTS,
            ("binance", "coinbase", "kraken", "delist", "listing", "exchange halt"),
        ),
        (
            FinancialEventType.MONETARY_POLICY,
            ("fomc", "federal reserve", "ecb", "bank of england", "monetary policy", "qe", "qt"),
        ),
        (
            FinancialEventType.INTEREST_RATES,
            ("rate hike", "rate cut", "interest rate", "basis points", "bps", "fed funds"),
        ),
        (FinancialEventType.INFLATION, ("cpi", "ppi", "pce", "inflation", "consumer price")),
        (FinancialEventType.EMPLOYMENT, ("nfp", "nonfarm", "unemployment", "payroll", "jobless")),
        (FinancialEventType.GDP, ("gdp", "gross domestic product", "economic growth")),
        (
            FinancialEventType.CORPORATE_EARNINGS,
            ("earnings", "eps", "quarterly results", "guidance", "revenue beat", "revenue miss"),
        ),
        (
            FinancialEventType.COMPANY_ANNOUNCEMENTS,
            ("merger", "acquisition", "buyback", "dividend", "ceo", "cfo", "ipo"),
        ),
        (
            FinancialEventType.REGULATORY_CHANGES,
            (
                "sec ",
                "cftc",
                "finra",
                "regulation",
                "lawsuit",
                "enforcement",
                "sanction",
                "antitrust",
            ),
        ),
        (
            FinancialEventType.COMMODITY_SUPPLY_DEMAND,
            (
                "opec",
                "crude oil",
                "inventories",
                "eia",
                "supply disruption",
                "production cut",
                "gold demand",
            ),
        ),
        (
            FinancialEventType.GEOPOLITICAL,
            ("tariff", "war", "geopolitical", "embargo", "conflict", "election"),
        ),
        (
            FinancialEventType.MARKET_DISRUPTION,
            (
                "circuit breaker",
                "flash crash",
                "trading halt",
                "liquidity crisis",
                "bank run",
                "default",
            ),
        ),
    ]
    for event_type, keywords in rules:
        if any(kw in text_lower for kw in keywords):
            return event_type
    return FinancialEventType.OTHER


def score_asset_sentiment(
    text_lower: str,
    *,
    target_symbol: str | None = None,
    asset_class: AssetClass | None = None,
) -> tuple[SentimentLabel, float]:
    """Score sentiment relative to a target asset/class rather than headline tone alone."""
    label, base_score = _score_sentiment(text_lower)
    sym = (target_symbol or "").strip().upper()

    # Macro rate semantics: hawkish hikes tend to strengthen USD and pressure risk assets/gold
    is_hawkish = any(
        w in text_lower for w in ("rate hike", "hawkish", "tightening", "higher for longer")
    )
    is_dovish = any(w in text_lower for w in ("rate cut", "dovish", "stimulus", "easing"))

    if is_hawkish:
        if asset_class == AssetClass.FOREX and sym.startswith("USD"):
            return SentimentLabel.BULLISH, 0.6
        if asset_class in (
            AssetClass.CRYPTO,
            AssetClass.EQUITY,
            AssetClass.INDEX,
            AssetClass.COMMODITY,
        ) or sym in ("BTC", "ETH", "XAU", "GC", "SPY", "QQQ"):
            return SentimentLabel.BEARISH, -0.6
    if is_dovish:
        if asset_class == AssetClass.FOREX and sym.startswith("USD"):
            return SentimentLabel.BEARISH, -0.6
        if asset_class in (
            AssetClass.CRYPTO,
            AssetClass.EQUITY,
            AssetClass.INDEX,
            AssetClass.COMMODITY,
        ) or sym in ("BTC", "ETH", "XAU", "GC", "SPY", "QQQ"):
            return SentimentLabel.BULLISH, 0.6

    return label, base_score


def compute_relevance_score(
    *,
    extracted_assets: list[str],
    market_classes: list[AssetClass],
    tier: SourceCredibilityTier,
    event_type: FinancialEventType,
    published_at: datetime,
    ref_now: datetime,
    target_symbol: str | None = None,
    target_asset_class: AssetClass | None = None,
) -> float:
    """Compute [0, 1] relevance score from symbol/class match, credibility, event, and recency."""
    score = 0.2
    if target_symbol:
        clean_target = target_symbol.strip().upper().replace("/", "")
        if any(clean_target in a.replace("/", "") or a in clean_target for a in extracted_assets):
            score += 0.35
    elif extracted_assets:
        score += 0.15

    if target_asset_class and target_asset_class in market_classes:
        score += 0.2
    elif not target_asset_class:
        score += 0.1

    if tier == SourceCredibilityTier.TIER_1_OFFICIAL:
        score += 0.2
    elif tier == SourceCredibilityTier.TIER_1_WIRE:
        score += 0.15
    elif tier == SourceCredibilityTier.TIER_2_FINANCIAL:
        score += 0.1

    if event_type != FinancialEventType.OTHER:
        score += 0.05

    age_hours = max((ref_now - published_at).total_seconds() / 3600.0, 0.0)
    if age_hours <= 4:
        score += 0.1
    elif age_hours <= 24:
        score += 0.05
    elif age_hours > 72:
        score -= 0.1

    return round(min(max(score, 0.0), 1.0), 4)


def _headline_tokens(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9]{3,}", text.lower()))
    return tokens - {"the", "and", "for", "with", "from", "this", "that", "into", "over"}


def _jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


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
        max_age_hours: float = 72.0,
        filter_stale: bool = False,
        target_symbol: str | None = None,
        target_asset_class: AssetClass | None = None,
    ) -> list[ProcessedNewsItem]:
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        seen_urls: set[str] = set()
        seen_exact_headlines: set[str] = set()
        # Keep representative (tokens, group_id, index_in_processed) for cross-provider similarity
        clusters: list[tuple[set[str], str, int]] = []
        processed: list[ProcessedNewsItem] = []

        for art in articles:
            headline = sanitize_untrusted_text(art.headline)
            safe_summary = sanitize_untrusted_text(art.summary)
            if not headline or not art.url.strip():
                continue

            norm_url = normalize_url(art.url)
            pub_ts = (
                art.published_at.astimezone(UTC)
                if art.published_at.tzinfo
                else art.published_at.replace(tzinfo=UTC)
            )
            ret_ts = (
                art.retrieved_at.astimezone(UTC)
                if art.retrieved_at and art.retrieved_at.tzinfo
                else (art.retrieved_at.replace(tzinfo=UTC) if art.retrieved_at else ref_now)
            )
            # Reject invalid timestamps > 15 minutes in the future
            if pub_ts > ref_now + timedelta(minutes=15):
                continue

            age_hours = max((ref_now - pub_ts).total_seconds() / 3600.0, 0.0)
            is_stale = art.timestamp_missing or age_hours > max_age_hours
            if filter_stale and is_stale:
                continue

            dedup_key = re.sub(r"[^a-z0-9]", "", headline.lower())[:80]
            if norm_url in seen_urls or dedup_key in seen_exact_headlines:
                continue
            seen_urls.add(norm_url)
            seen_exact_headlines.add(dedup_key)

            tokens = _headline_tokens(headline)
            matched_group_idx: int | None = None
            for idx, (cluster_tokens, _gid, proc_idx) in enumerate(clusters):
                if _jaccard_similarity(tokens, cluster_tokens) >= 0.72:
                    matched_group_idx = proc_idx
                    group_id = clusters[idx][1]
                    break
            else:
                group_id = hashlib.sha256(dedup_key.encode("utf-8")).hexdigest()[:12]

            if matched_group_idx is not None:
                existing = processed[matched_group_idx]
                sources = list(dict.fromkeys([*existing.duplicate_sources, art.provider]))
                processed[matched_group_idx] = existing.model_copy(
                    update={
                        "duplicate_count": existing.duplicate_count + 1,
                        "duplicate_sources": sources,
                    }
                )
                # Cross-provider exact/near-duplicate headline: grouped without duplicating output
                continue

            combined_text = f"{headline} {safe_summary}".strip()
            text_lower = combined_text.lower()

            tier = classify_credibility(art.publisher)
            category, markets = _categorize_and_markets(text_lower, art.raw_category)
            event_type = classify_financial_event(text_lower)
            sentiment_label, sentiment_score = score_asset_sentiment(
                text_lower, target_symbol=target_symbol, asset_class=target_asset_class
            )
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

            relevance = compute_relevance_score(
                extracted_assets=extracted,
                market_classes=markets,
                tier=tier,
                event_type=event_type,
                published_at=pub_ts,
                ref_now=ref_now,
                target_symbol=target_symbol,
                target_asset_class=target_asset_class,
            )
            confidence = round(
                min(
                    1.0,
                    (
                        0.85
                        if tier == SourceCredibilityTier.TIER_1_OFFICIAL
                        else 0.75
                        if tier == SourceCredibilityTier.TIER_1_WIRE
                        else 0.6
                        if tier == SourceCredibilityTier.TIER_2_FINANCIAL
                        else 0.45
                    )
                    * (0.7 if art.timestamp_missing else 1.0),
                ),
                4,
            )

            impact_note = (
                f"{importance.value.upper()} {event_type.value} catalyst "
                f"({sentiment_label.value}, score={sentiment_score:+.2f}); "
                "sentiment is not a guaranteed price outcome."
            )

            matched_bars: list[OHLCVBar] | None = None
            if bars_by_symbol:
                for sym in extracted:
                    if sym in bars_by_symbol:
                        matched_bars = bars_by_symbol[sym]
                        break
            corr_note = _compute_price_reaction(pub_ts, matched_bars)

            clusters.append((tokens, group_id, len(processed)))
            processed.append(
                ProcessedNewsItem(
                    id=art.external_id or group_id,
                    headline=headline,
                    publisher=art.publisher,
                    url=art.url,
                    normalized_url=norm_url,
                    provider=art.provider,
                    published_at=pub_ts,
                    retrieved_at=ret_ts,
                    event_time=art.event_time,
                    duplicate_group_id=group_id,
                    duplicate_count=1,
                    duplicate_sources=[art.provider],
                    credibility_tier=tier,
                    extracted_assets=extracted[:10],
                    market_classes=markets,
                    category=category,
                    event_type=event_type,
                    language=art.language,
                    sentiment_label=sentiment_label,
                    sentiment_score=sentiment_score,
                    relevance_score=relevance,
                    confidence_score=confidence,
                    importance=importance,
                    potential_impact=impact_note,
                    correlation_note=corr_note,
                    is_delayed=art.is_delayed,
                    is_stale=is_stale,
                    timestamp_missing=art.timestamp_missing,
                    summary=safe_summary,
                )
            )

        return sorted(processed, key=lambda x: x.published_at, reverse=True)
