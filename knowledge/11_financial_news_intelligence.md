# 11. Financial News Intelligence

## 1. Introduction
Financial news intelligence is the systematic ingestion, filtering, verification, and classification of breaking headlines, corporate disclosures, regulatory announcements, and geopolitical developments to assess whether fundamental catalysts support or invalidate a market thesis.

## 2. Complete Concept Explanation
News sources vary dramatically in reliability, latency, and market relevance:
- **Primary / Regulatory Sources**: SEC EDGAR filings (8-K, 10-K, 10-Q), central bank statements (Federal Reserve, ECB), exchange notices, and official government statistical releases (BLS, BEA).
- **Tier-1 Financial Wires**: Reuters, Bloomberg, Dow Jones Newswires, Financial Times.
- **Secondary / Social Feeds**: Aggregators, social media, and unverified blogs (high rumor/noise ratio).

## 3. How the Concept Works
1. **Ingestion & Deduplication**: Collect headlines via Layer 2 `NewsProvider` adapters, deduplicating syndicated reprints of the same story.
2. **Entity & Asset Mapping**: Link headlines to affected tickers, sectors, currencies, or commodities.
3. **Novelty vs. Priced-In Assessment**: Markets react to **new, unexpected information**, not recycled commentary. A headline repeating yesterday's consensus has near-zero incremental impact.

## 4. Mathematical Formulas
- **Exponential Catalyst Decay Score (Conceptual)**:
  $$S_{\text{news}}(t) = S_0 \cdot e^{-\lambda (t - t_0)}$$
  Where $S_0 \in [-1, 1]$ is initial sentiment polarity, $t_0$ is publication time, and $\lambda$ is the decay constant (faster for intraday headlines, slower for structural policy shifts).

## 5. Realistic Examples
- **8-K Material Event vs. Blog Rumor**: A biotech stock spikes 18% on an unconfirmed social-media rumor, then crashes when the company files an SEC Form 8-K denying acquisition talks. Primary regulatory filings override secondary chatter.

## 6. Practical Applications
- Filtering out trading setups on single stocks ahead of unscheduled M&A, FDA, or SEC 8-K catalysts.
- Enriching Layer 2 `MarketAnalysis` with structured `NewsItem` context and sentiment scores.

## 7. Entry and Exit Considerations
- Never enter a technical breakout without checking whether a breaking headline is driving an unsustainable spike or halt risk.
- Tighten risk or flatten exposure when unexpected material negative news contradicts an open position.

## 8. Advantages
- Prevents technical models from trading blindly into fundamental regime breaks.
- Explains *why* volatility and correlations suddenly shift.

## 9. Disadvantages
- High noise-to-signal ratio; NLP sentiment scores frequently misread sarcasm, negation, or "beat expectations but lowered guidance" nuances.

## 10. Common Mistakes
- Reacting to clickbait headlines without checking the primary source or whether the news is already priced in.
- Treating raw sentiment polarity ($+0.8$) as a standalone buy signal without checking price action and valuation.

## 11. Limitations
- By the time retail news feeds display a headline, institutional HFT/news-algos have often already repriced the top of book within milliseconds.

## 12. When Not to Use It
- Do not chase fast-moving headlines seconds after release with market orders—spreads are widest and slippage is highest.

## 13. How AI Should Interpret It
- Prioritize primary sources (SEC filings, central bank releases) over commentary.
- Always check publication timestamp (`published_at`) to distinguish fresh catalysts from stale news.
- Never invent or extrapolate unverified news; if `NewsProvider` returns no data, state that news context is unavailable.

## 14. Related Concepts
- [12. News Impact Analysis](12_news_impact_analysis.md)
- [13. Economic Calendar Intelligence](13_economic_calendar_intelligence.md)
- [25. Trading Regulations](25_trading_regulations.md)

## 15. Research Sources
- SEC EDGAR — Company Filings & Form 8-K Guide: https://www.sec.gov/edgar/searchedgar/companysearch
- SEC Investor.gov — How to Read an 8-K: https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/how-read-8-k
