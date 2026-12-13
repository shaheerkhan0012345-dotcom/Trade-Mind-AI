# 12. News Impact Analysis

## 1. Introduction
News impact analysis evaluates *how* and *how much* a news catalyst will affect asset prices by comparing the actual release against prior market expectations ("consensus"), assessing second-order cross-asset effects, and tracking post-news price acceptance or rejection.

## 2. Complete Concept Explanation
Markets do not move on "good" or "bad" news in isolation; they move on **surprise relative to expectations**:
- **Beat & Raise vs. Beat & Lower**: A company beating EPS estimates by 5% can still drop 10% if forward guidance is cut.
- **"Buy the Rumor, Sell the News"**: When an anticipated positive catalyst is already priced in during a multi-week rally, the actual announcement often triggers profit-taking.
- **First-Order vs. Second-Order Impact**: Higher-than-expected CPI first boosts yields and USD (first-order), which then pressures rate-sensitive growth stocks and gold (second-order).

## 3. How the Concept Works
1. **Benchmark Expectations**: Compare actual outcome vs. consensus forecast and whispered/implied expectations (e.g., options-implied move).
2. **Measure Initial Reaction vs. Follow-Through**: Observe the first 15–60 minutes after a release; genuine regime shifts hold their gains/losses, whereas liquidity-driven spikes often mean-revert.
3. **Cross-Asset Confirmation**: Check whether bonds, currencies, and sector peers confirm the move.

## 4. Mathematical Formulas
- **Standardized Earnings / Macro Surprise**:
  $$\text{Surprise}_{\sigma} = \frac{\text{Actual} - \text{Consensus}}{\sigma_{\text{estimates}}}$$
- **Options-Implied Expected Move (Straddle Approximation)**:
  $$\text{Implied Move (\%)} \approx \frac{\text{ATM Call} + \text{ATM Put}}{\text{Underlying Price}}$$

## 5. Realistic Examples
- **Hawkish Fed Hold**: The Federal Reserve leaves rates unchanged (matching consensus), so the headline itself is zero surprise. However, the Summary of Economic Projections (dot plot) removes two expected rate cuts for the following year—causing 2-year Treasury yields and `DXY` to surge while `QQQ` sells off.

## 6. Practical Applications
- Gauging whether a post-earnings or post-macro move has fundamental legs or is an overreaction.
- Avoiding false interpretations of headline numbers without reading guidance or revisions.

## 7. Entry and Exit Considerations
- Allow initial post-news volatility (spread widening and whipsaws) to settle before entering continuation or fade setups.
- Exit or hedge positions if the post-news reaction invalidates the underlying thesis even if the headline looked favorable.

## 8. Advantages
- Prevents naive "good news = buy" mistakes.
- Integrates expectations, options-implied volatility, and cross-asset confirmation.

## 9. Disadvantages
- Consensus expectations and "whisper numbers" are not always cleanly observable in free datasets.

## 10. Common Mistakes
- Trading purely on a headline number while ignoring revisions to prior months (e.g., NFP prior-month revisions) or forward guidance.
- Assuming the initial 30-second spike is the true directional move.

## 11. Limitations
- Market positioning prior to the release (crowded longs/shorts) can overpower the fundamental surprise in the short run.

## 12. When Not to Use It
- Do not attempt to predict binary surprise direction ahead of releases without an explicit options or volatility-defined risk structure.

## 13. How AI Should Interpret It
- Always frame news impact as **Actual vs. Expected + Guidance/Revisions**, never as an absolute good/bad label.
- Highlight second-order cross-asset linkages (rates $\rightarrow$ USD $\rightarrow$ equities/gold/crypto).

## 14. Related Concepts
- [11. Financial News Intelligence](11_financial_news_intelligence.md)
- [13. Economic Calendar Intelligence](13_economic_calendar_intelligence.md)
- [24. Portfolio Management and Monitoring](24_portfolio_management_and_monitoring.md)

## 15. Research Sources
- Federal Reserve — Summary of Economic Projections & FOMC Statements: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
- European Central Bank (ECB) — Monetary Policy Decisions: https://www.ecb.europa.eu/press/pr/activities/mopo/html/index.en.html
