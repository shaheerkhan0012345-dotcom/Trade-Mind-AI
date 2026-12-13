# 01. Financial Market Fundamentals

## 1. Introduction
Financial markets are organized venues and over-the-counter (OTC) networks where participants transfer capital, price risk, and exchange financial instruments such as equities, currencies, fixed-income securities, commodities, and derivatives. Understanding market microstructure—how liquidity, order matching, spreads, and settlement operate—is the prerequisite for every higher-level trading strategy.

## 2. Complete Concept Explanation
Financial markets serve two primary economic functions: **price discovery** (aggregating dispersed information into a continuously updating market price) and **liquidity provision** (allowing participants to convert assets to cash or hedge exposures with minimal friction).

Key structural components include:
- **Primary vs. Secondary Markets**: Primary markets handle new issuance (IPOs, bond auctions); secondary markets handle ongoing trading among investors.
- **Centralized Exchanges vs. OTC Markets**: Exchanges (e.g., NYSE, Nasdaq, CME Group) use central limit order books (CLOBs) and clearinghouses to mitigate counterparty risk. OTC markets (e.g., spot FX, interbank swaps) operate through dealer networks and bilateral credit agreements.
- **Market Participants**: Retail traders, institutional asset managers, market makers (liquidity providers), high-frequency trading (HFT) firms, corporate hedgers, and central banks.

## 3. How the Concept Works
When a participant submits an order, it enters a matching engine (on an exchange) or a dealer quote stream (OTC):
1. **Bid and Ask**: The **bid** is the highest price a buyer is willing to pay; the **ask** (offer) is the lowest price a seller is willing to accept.
2. **Bid-Ask Spread**: The difference between the best ask and best bid represents the immediate transaction cost of crossing the spread.
3. **Liquidity & Depth**: Market depth measures the volume resting at each price level beyond the top of book. Thin books experience larger price impact (slippage) for a given order size.
4. **Settlement & Clearing**: Clearinghouses novate trades—becoming the buyer to every seller and seller to every buyer—to eliminate bilateral default risk.

## 4. Mathematical Formulas
- **Bid-Ask Spread (Absolute and Basis Points)**:
  $$\text{Spread} = P_{\text{ask}} - P_{\text{bid}}$$
  $$\text{Spread (bps)} = \frac{P_{\text{ask}} - P_{\text{bid}}}{P_{\text{mid}}} \times 10{,}000, \quad P_{\text{mid}} = \frac{P_{\text{ask}} + P_{\text{bid}}}{2}$$
- **Simple Return & Log Return**:
  $$R_t = \frac{P_t - P_{t-1}}{P_{t-1}}, \quad r_t = \ln\left(\frac{P_t}{P_{t-1}}\right)$$
- **Transaction Cost Impact (Round-Trip)**:
  $$\text{Round-Trip Cost} \approx \text{Spread} + 2 \times \text{Commission} + \text{Slippage}$$

## 5. Realistic Examples
- **Liquid Large-Cap Equity (e.g., AAPL during regular hours)**: Bid \$225.00, Ask \$225.01. Midpoint is \$225.005; spread is \$0.01 or ~0.44 bps. A 100-share market order fills with negligible slippage.
- **Illiquid Small-Cap / Off-Hours**: Bid \$14.20, Ask \$14.45. Midpoint is \$14.325; spread is \$0.25 or ~174.5 bps. Crossing the spread immediately costs ~1.75% before the position moves.

## 6. Practical Applications
- Selecting liquid instruments and active trading sessions to minimize spread and slippage drag.
- Benchmarking whether a strategy's expected return per trade exceeds round-trip friction costs.
- Distinguishing exchange-cleared instruments (standardized margin, central clearing) from OTC instruments (dealer credit/spread risk).

## 7. Entry and Exit Considerations
- Prefer **limit orders** in wide-spread or thin-book environments to control execution price.
- Avoid market orders at market open/close auctions or during sudden liquidity vacuums unless immediate execution is mandatory.

## 8. Advantages
- Provides a rigorous baseline for evaluating any asset class before applying technical or quantitative models.
- Reduces hidden execution drag by quantifying spread, fee, and liquidity costs upfront.

## 9. Disadvantages
- Microstructure metrics (book depth, quote-to-trade ratios) change rapidly during volatility spikes and cannot be inferred from daily OHLCV bars alone.

## 10. Common Mistakes
- Backtesting with zero transaction costs or assuming fills at the midpoint instead of the bid/ask.
- Treating illiquid assets as if they have the same execution characteristics as benchmark indices or major FX pairs.

## 11. Limitations
- Historical volume and spread averages do not guarantee future liquidity during macro shocks or trading halts.

## 12. When Not to Use It
- Do not rely on static spread assumptions during major news releases, market opens, or flash-crash events where liquidity providers pull quotes.

## 13. How AI Should Interpret It
- Always inspect asset class, session timing, and liquidity before recommending an instrument or order type.
- Never assume zero friction: factor spread and slippage into every risk-reward and expectancy calculation.

## 14. Related Concepts
- [02. Cryptocurrency Markets](02_cryptocurrency_markets.md)
- [03. Forex Markets](03_forex_markets.md)
- [04. Stocks, Indices and Commodities](04_stocks_indices_and_commodities.md)
- [19. Trade Execution](19_trade_execution.md)

## 15. Research Sources
- SEC Investor.gov — How Markets Work & Order Execution: https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work
- Bank for International Settlements (BIS) — Market Structure & Liquidity Publications: https://www.bis.org/
- CME Group — Introduction to Futures & Clearing: https://www.cmegroup.com/education/courses/introduction-to-futures.html
