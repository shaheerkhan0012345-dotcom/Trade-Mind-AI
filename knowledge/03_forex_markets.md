# 03. Forex Markets

## 1. Introduction
The foreign exchange (FX) market is the largest and most liquid financial market globally. According to the **Bank for International Settlements (BIS) 2025 Triennial Central Bank Survey**, global FX turnover reached **\$9.6 trillion per day** (up from \$7.5 trillion in 2022), with the US dollar involved in **89%** of all trades, followed by the euro (28.9%) and Japanese yen (16.8%).

## 2. Complete Concept Explanation
FX trading involves simultaneously buying one currency and selling another, quoted in pairs (`BASE/QUOTE`, e.g., `EUR/USD`):
- **Major Pairs**: Pair USD with other G10 currencies (`EUR/USD`, `USD/JPY`, `GBP/USD`, `USD/CHF`, `USD/CAD`, `AUD/USD`, `NZD/USD`).
- **Crosses & Exotics**: Pairs without USD (`EUR/GBP`, `EUR/JPY`) or involving emerging-market currencies (`USD/MXN`, `USD/TRY`), which carry wider spreads and higher event/gap risk.
- **Instruments**: Spot FX (\$3.0T/day), FX Swaps (\$4.0T/day), Outright Forwards (\$1.8T/day), and FX Options.
- **Decentralized 24/5 Structure**: FX trades continuously from Sydney open (Sunday 5:00 p.m. ET) to New York close (Friday 5:00 p.m. ET), peaking during the London–New York overlap (8:00 a.m.–12:00 p.m. ET).

## 3. How the Concept Works
1. **Quote Convention**: `EUR/USD = 1.0850` means 1 Euro costs 1.0850 US Dollars.
2. **Pips & Pipettes**: A **pip** is typically the 4th decimal place (`0.0001`) for most pairs and the 2nd decimal place (`0.01`) for JPY pairs (`USD/JPY`). A pipette is one-tenth of a pip.
3. **Carry & Rollover (Swap)**: Holding a spot FX position past the 5:00 p.m. ET rollover incurs or earns interest based on the interest rate differential between the two central banks, plus broker financing spread.

## 4. Mathematical Formulas
- **Pip Value (when account currency = quote currency)**:
  $$\text{Pip Value} = \text{Lot Size (Units)} \times \text{Pip Size}$$
  For 1 standard lot ($100{,}000$ units) of `EUR/USD`: $100{,}000 \times 0.0001 = \$10.00/\text{pip}$.
- **Pip Value (when account currency = base currency, e.g., USD account trading `USD/JPY`)**:
  $$\text{Pip Value} = \frac{\text{Lot Size} \times \text{Pip Size}}{\text{Exchange Rate}}$$
- **Uncovered Interest Rate Parity (Theoretical Carry)**:
  $$\mathbb{E}\left[\frac{S_{t+1}}{S_t}\right] \approx \frac{1 + i_{\text{quote}}}{1 + i_{\text{base}}}$$

## 5. Realistic Examples
- **Position Sizing on `EUR/USD`**: With a \$50,000 USD account and 1% max risk (\$500), a trader sets a 25-pip stop-loss. Required dollar-per-pip is $\$500 / 25 = \$20/\text{pip}$, which equals **2.0 standard lots** ($200{,}000$ units).
- **Session Liquidity Effect**: `EUR/USD` spread may be 0.1–0.3 pips during the London–NY overlap, but widen to 2–5+ pips during the 5:00 p.m. ET rollover window.

## 6. Practical Applications
- Aligning intraday strategies with peak liquidity windows (London open, NY open, London–NY overlap).
- Incorporating central bank rate expectations and yield differentials into medium-term directional bias.
- Managing overnight swap costs and weekend gap risk on Friday closes.

## 7. Entry and Exit Considerations
- Avoid entering or placing tight stops right before the 5:00 p.m. ET daily rollover when spreads widen sharply.
- Respect high-impact scheduled releases (CPI, NFP, FOMC, ECB, BoJ) where slippage can exceed stop distances.

## 8. Advantages
- Deepest spot liquidity in major pairs, tight spreads, and 24/5 continuous access.
- Clear macroeconomic drivers (interest rate differentials, inflation, central bank policy).

## 9. Disadvantages
- OTC market structure means retail traders face broker-specific pricing, execution quality, and no centralized volume tape.
- High retail leverage availability often leads to rapid account blowups.

## 10. Common Mistakes
- Trading exotic pairs with major-pair position sizing without adjusting for wider spreads and volatility.
- Confusing correlated pairs (e.g., going long `EUR/USD` and `GBP/USD` simultaneously) and accidentally doubling USD short exposure.

## 11. Limitations
- Spot FX lacks centralized exchange volume; tick volume is a proxy for activity rather than true notional volume.

## 12. When Not to Use It
- Avoid trading thin Asian-session ranges on European/US pairs with breakout assumptions, and avoid holding unhedged leveraged positions across surprise central bank interventions.

## 13. How AI Should Interpret It
- Treat FX as a macro-driven, relative-value market (one currency vs. another), not an isolated asset.
- Always compute pip value in the account's base currency before sizing a trade, and flag correlated USD exposure.

## 14. Related Concepts
- [01. Financial Market Fundamentals](01_financial_market_fundamentals.md)
- [13. Economic Calendar Intelligence](13_economic_calendar_intelligence.md)
- [17. Risk Management](17_risk_management.md)
- [25. Trading Regulations](25_trading_regulations.md)

## 15. Research Sources
- Bank for International Settlements (BIS) — 2025 Triennial Central Bank Survey of FX and OTC Derivatives: https://www.bis.org/statistics/rpfx25.htm
- Federal Reserve — Foreign Exchange Rates (H.10): https://www.federalreserve.gov/releases/h10/current/
- CFTC — Foreign Currency (Forex) Trading Fraud & Risk Advisories: https://www.cftc.gov/LearnAndProtect/AdvisoriesAndArticles/fraudadv_forex.html
