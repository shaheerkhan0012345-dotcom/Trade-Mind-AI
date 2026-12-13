# 04. Stocks, Indices and Commodities

## 1. Introduction
Equities, equity indices, and commodities represent distinct pillars of global capital markets, each with unique valuation drivers, trading hours, contract specifications, and settlement mechanics.

## 2. Complete Concept Explanation
- **Stocks (Equities)**: Fractional ownership in corporations. Driven by earnings, revenue growth, margins, interest rates, and sector rotation. Traded on exchanges (NYSE, Nasdaq) with pre-market, regular (9:30 a.m.–4:00 p.m. ET), and after-hours sessions.
- **Equity Indices**: Capitalization-weighted or price-weighted baskets (e.g., S&P 500, Nasdaq-100, Dow Jones) traded via ETFs (`SPY`, `QQQ`), CFDs, or exchange-listed futures (`ES`, `NQ` on CME).
- **Commodities**: Raw physical goods—Energy (`CL` Crude Oil, `NG` Natural Gas), Metals (`GC` Gold, `SI` Silver, `HG` Copper), and Agriculture (`ZC` Corn, `ZW` Wheat)—primarily priced and hedged via standardized futures contracts.

## 3. How the Concept Works
1. **Equity Settlement & Corporate Actions**: Stocks experience earnings gaps, dividends, splits, and short-borrow constraints.
2. **Futures Specifications (CME Group)**: Futures standardize **contract size**, **tick size/value**, **expiration months**, and **settlement** (cash-settled like `ES` vs. physically deliverable like `CL` or `GC`).
3. **Term Structure (Contango vs. Backwardation)**: Commodity futures trade across delivery months; when later months cost more than spot/front-month (contango), rolling long positions incurs negative roll yield.

## 4. Mathematical Formulas
- **Futures Notional Value**:
  $$\text{Notional Value} = \text{Futures Price} \times \text{Contract Multiplier}$$
  Example (`ES` E-mini S&P 500, multiplier = 50): At $5{,}500$, notional is $5{,}500 \times 50 = \$275{,}000$.
- **Futures Tick Value**:
  $$\text{Tick Value} = \text{Minimum Price Fluctuation} \times \text{Contract Multiplier}$$
  For `ES`: $0.25 \times 50 = \$12.50/\text{tick}$.
- **Dividend-Adjusted Total Return (Equities)**:
  $$R_{\text{total}} = \frac{P_t - P_{t-1} + D_t}{P_{t-1}}$$

## 5. Realistic Examples
- **E-mini S&P 500 (`ES`) Risk**: Buying 1 `ES` contract with a 10-point stop-loss (40 ticks) risks $40 \times \$12.50 = \$500$. Using Micro E-mini (`MES`, \$1.25/tick) reduces the same 10-point stop risk to \$50, enabling granular sizing.
- **Earnings Gap in Single Stocks**: A stock closes at \$150 before earnings and opens at \$125 the next morning (-16.7%), gapping straight through a \$145 stop-loss order.

## 6. Practical Applications
- Using index futures or ETFs for macro/systematic strategies without single-company earnings gap risk.
- Checking CME contract specifications, expiration/rollover dates, and inventory reports (e.g., EIA weekly petroleum status for `CL`).

## 7. Entry and Exit Considerations
- In equities, avoid holding unhedged swing positions across earnings announcements unless earnings volatility is the explicit strategy.
- In commodities/futures, roll positions before first notice day (for physically settled contracts) to avoid delivery obligations.

## 8. Advantages
- **Equities**: Massive universe, fundamental catalysts, clear regulatory disclosures (10-K, 10-Q).
- **Index & Commodity Futures**: Centralized clearing, transparent volume/open interest, no PDT rule under CFTC oversight, and nearly 24-hour Globex access.

## 9. Disadvantages
- **Equities**: Overnight gap risk, short-selling borrow fees, and intraday margin rules (FINRA Rule 4210).
- **Commodities**: Sharp weather/geopolitical shocks, contango roll drag, and limit-up/limit-down circuit breakers.

## 10. Common Mistakes
- Trading full-size futures (`ES`, `CL`) on small accounts instead of Micro contracts (`MES`, `MCL`).
- Ignoring contract rollover dates, resulting in distorted continuous-chart levels or unexpected margin calls.

## 11. Limitations
- Continuous back-adjusted futures charts can distort historical percentage returns or absolute price levels if roll gaps are not handled carefully.

## 12. When Not to Use It
- Do not trade single-stock breakouts during pre-market/after-hours thin liquidity, and do not hold expiring physically settled commodity futures past broker cutoffs.

## 13. How AI Should Interpret It
- Always identify whether an instrument is cash-settled or physically delivered, its tick/multiplier spec, and whether upcoming earnings/inventory/roll dates affect the holding period.

## 14. Related Concepts
- [01. Financial Market Fundamentals](01_financial_market_fundamentals.md)
- [10. Volume and Order Flow](10_volume_and_order_flow.md)
- [13. Economic Calendar Intelligence](13_economic_calendar_intelligence.md)
- [25. Trading Regulations](25_trading_regulations.md)

## 15. Research Sources
- CME Group — E-mini S&P 500 Futures Contract Specs: https://www.cmegroup.com/markets/equities/sp/e-mini-sandp500.contractSpecs.html
- CME Group — Crude Oil (`CL`) Contract Specs: https://www.cmegroup.com/markets/energy/crude-oil/light-sweet-crude.contractSpecs.html
- SEC Investor.gov — Stocks & Corporate Disclosures: https://www.investor.gov/introduction-investing/investing-basics/investment-products/stocks
