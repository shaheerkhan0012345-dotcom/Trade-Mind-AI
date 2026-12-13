# 13. Economic Calendar Intelligence

## 1. Introduction
Economic calendar intelligence tracks scheduled macroeconomic releases and central bank policy meetings to manage event risk, anticipate volatility expansion, and align directional bias with monetary policy regimes.

## 2. Complete Concept Explanation
Major market-moving calendar events are categorized by impact tier:
- **Central Bank Decisions**: Federal Reserve (FOMC — 8 scheduled meetings/year; statements at 2:00 p.m. ET, press conference at 2:30 p.m. ET, minutes 3 weeks later), ECB Governing Council, Bank of England (BoE), Bank of Japan (BoJ).
- **Inflation Releases**: Consumer Price Index (CPI), Producer Price Index (PPI), and Personal Consumption Expenditures (PCE — the Fed's preferred 2% inflation gauge).
- **Labor & Growth Releases**: US Nonfarm Payrolls (NFP) and Unemployment Rate, JOLTS, GDP, ISM Manufacturing/Services PMI, Retail Sales.
- **Sector-Specific Scheduled Reports**: EIA Weekly Petroleum Status (Crude Oil `CL`), USDA WASDE (Agriculture).

## 3. How the Concept Works
1. **Pre-Event Compression**: Liquidity providers widen spreads and reduce book depth minutes before high-impact releases (`EventImpact.HIGH`).
2. **Release Shock**: Algos reprice rates, FX, and index futures instantaneously based on `Actual - Forecast` and prior-period revisions.
3. **Event-Risk Blackout Windows**: Disciplined trading systems enforce blackout windows (e.g., no new intraday entries 15–30 minutes before and after Tier-1 releases) to avoid stop-slippage.

## 4. Mathematical Formulas
- **Surprise Percentage / Basis-Point Deviation**:
  $$\Delta_{\text{surprise}} = \text{Actual} - \text{Consensus Forecast}$$
- **Real Interest Rate (Fisher Approximation)**:
  $$r_{\text{real}} \approx i_{\text{nominal}} - \pi_{\text{expected}}$$
  Where rising real yields typically strengthen the domestic currency and pressure non-yielding assets (gold) and high-duration growth equities.

## 5. Realistic Examples
- **FOMC Blackout Protection**: A trader sees a textbook 15m `EUR/USD` breakout at 1:50 p.m. ET on FOMC day. Consulting `CalendarProvider` reveals an FOMC Rate Decision at 2:00 p.m. ET. The system blocks the entry, avoiding a 70-pip whipsaw at 2:00 p.m.

## 6. Practical Applications
- Automating pre-trade `CalendarProvider` checks in Layer 2 before emitting any short-term `TradeSignal`.
- Adjusting position size downward or hedging ahead of scheduled Tier-1 events.

## 7. Entry and Exit Considerations
- Tighten stops or reduce exposure on open intraday trades prior to Tier-1 releases.
- Wait 15–30 minutes post-release for spreads to normalize and the true directional trend to emerge.

## 8. Advantages
- Eliminates avoidable "surprise" losses caused by unmonitored scheduled releases.
- Anchors trading to the primary drivers of institutional capital flows (central bank dual mandates: employment and price stability).

## 9. Disadvantages
- Event impact varies by macro regime (e.g., CPI dominates during high-inflation cycles; NFP/unemployment dominates when recession fears rise).

## 10. Common Mistakes
- Trading tight-stop intraday setups right through NFP or FOMC announcements.
- Ignoring timezone conversions (ET vs. UTC vs. local time) on calendar feeds.

## 11. Limitations
- Unscheduled geopolitical shocks or emergency central bank interventions do not appear on any economic calendar.

## 12. When Not to Use It
- Do not assume a `LOW` impact event cannot move markets if it unexpectedly contradicts the prevailing macro narrative.

## 13. How AI Should Interpret It
- Always normalize calendar timestamps to UTC and check `EventImpact.HIGH` events within the holding horizon of any proposed trade.
- Flag FOMC, CPI, PCE, NFP, and ECB meetings explicitly in `MarketAnalysis.macro_risk_note`.

## 14. Related Concepts
- [03. Forex Markets](03_forex_markets.md)
- [11. Financial News Intelligence](11_financial_news_intelligence.md)
- [12. News Impact Analysis](12_news_impact_analysis.md)
- [17. Risk Management](17_risk_management.md)

## 15. Research Sources
- Federal Reserve — FOMC Calendars, Statements & Minutes: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
- Federal Reserve — Monetary Policy & Dual Mandate: https://www.federalreserve.gov/monetarypolicy/monetary-policy-what-are-its-goals-how-does-it-work.htm
- European Central Bank — Monetary Policy Calendar & Decisions: https://www.ecb.europa.eu/mopo/html/index.en.html
