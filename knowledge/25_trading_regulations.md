# 25. Trading Regulations

## 1. Introduction
Trading regulations govern leverage, margin, order handling, market manipulation, and investor protection across jurisdictions and asset classes. Building or operating trading software without respecting regulatory boundaries exposes users to account freezes, liquidations, and legal liability.

## 2. Complete Concept Explanation
Key US and global regulatory frameworks (note: regulations vary by jurisdiction and evolve over time):
- **US Equities & Options (SEC & FINRA)**:
  - **FINRA Rule 4210 (Margin Requirements)**: Governs maintenance margin and intraday margin standards. Notably, FINRA replaced the legacy \$25,000 Pattern Day Trader (PDT) framework with risk-based intraday margin standards (with broker-dealer transition periods extending through October 2027, so individual brokers may still enforce legacy PDT thresholds during migration).
  - **Regulation T (Federal Reserve)**: Standard initial margin (typically 50% for equity purchases) and good-faith / freeriding rules in cash accounts.
- **US Futures & Commodities (CFTC & NFA)**:
  - Regulated by the **Commodity Futures Trading Commission (CFTC)** and National Futures Association (NFA). FINRA equity PDT rules **do not apply** to CFTC-regulated futures; futures margin operates as a performance bond with exchange-set maintenance margins and broker-set intraday margins.
- **Market Integrity Rules**:
  - **Wash Sales (IRS / Tax)** & **Wash Trading (Illegal Market Manipulation)**: Buying and selling the same instrument to create artificial volume or misleading price activity is illegal on regulated exchanges.
  - **Spoofing & Layering**: Submitting non-bona fide orders with intent to cancel before execution to manipulate order-book perception (explicitly prohibited under the Dodd-Frank Act / CFTC & SEC rules).
- **Cryptocurrency & Global Frameworks**:
  - Spot crypto and derivatives face varying oversight (SEC/CFTC in the US, MiCA in the EU); retail crypto perpetuals and high leverage are restricted in several jurisdictions (e.g., US, UK).

## 3. How the Concept Works
1. Brokers enforce margin, cash-settlement (T+1 in US equities), and account-tier rules automatically at the pre-trade gate.
2. Automated trading systems must avoid abusive order patterns (excessive cancel-to-fill ratios, self-trading/wash orders, spoofing).
3. Advisory vs. Software Tooling: Open-source tools like TradeMind AI provide educational analysis and user-configured automation—not personalized registered investment advice.

## 4. Mathematical Formulas
- **Reg T Initial Equity Requirement (Long Equities)**:
  $$\text{Minimum Initial Equity} = 0.50 \times \text{Total Purchase Value}$$
- **Margin Call Trigger (Maintenance Margin $m$, e.g., 25%–30%)**:
  $$P_{\text{margin call}} = P_{\text{entry}} \cdot \frac{1 - \text{Initial Margin}}{1 - m}$$

## 5. Realistic Examples
- **Equity Margin vs. Futures Day Trading**: A trader with \$10,000 cannot rely on unlimited equity day-trading leverage at a broker still phasing out legacy PDT rules, whereas in CFTC-regulated Micro E-mini (`MES`) futures, FINRA PDT rules do not apply—though the account must still maintain required intraday/overnight performance-bond margin.

## 6. Practical Applications
- Designing Layer 3 broker adapters to respect T+1 cash settlement, margin availability, and self-trade prevention (STP) flags.
- Keeping `live_trading_enabled = false` by default so users explicitly authorize and assume responsibility for live order routing.

## 7. Entry and Exit Considerations
- Check broker-specific intraday vs. overnight margin cutoffs (especially 15 minutes before futures daily settlement/close) to avoid forced liquidations.

## 8. Advantages
- Regulatory compliance protects accounts from unexpected restrictions, forced liquidations, and market-integrity violations.

## 9. Disadvantages
- Cross-border regulatory fragmentation requires checking local rules before enabling specific asset classes or leverage.

## 10. Common Mistakes
- Assuming a rule from one asset class (e.g., crypto perpetuals or futures) applies identically to US equities.
- Running aggressive market-making/canceling loops on regulated exchanges without self-trade prevention or message-rate awareness.

## 11. Limitations
- Regulatory rules change (such as FINRA's Rule 4210 intraday margin transition and T+1 settlement); static assumptions quickly become outdated.

## 12. When Not to Use It
- Never bypass broker compliance checks, KYC/AML requirements, or jurisdiction restrictions.

## 13. How AI Should Interpret It
- Always include jurisdiction/asset-class caveats when discussing margin, leverage, or day-trading rules.
- Never provide personalized legal, tax, or regulated financial advice; state factual regulatory structure and cite official sources.

## 14. Related Concepts
- [02. Cryptocurrency Markets](02_cryptocurrency_markets.md)
- [03. Forex Markets](03_forex_markets.md)
- [04. Stocks, Indices and Commodities](04_stocks_indices_and_commodities.md)
- [19. Trade Execution](19_trade_execution.md)

## 15. Research Sources
- FINRA — Margin Rules & Rule 4210 Updates: https://www.finra.org/rules-guidance/rulebooks/finra-rules/4210
- SEC Investor.gov — Margin Accounts & Pattern Day Trading Education: https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work/margin-accounts
- CFTC — Market Integrity, Anti-Spoofing & Customer Protection: https://www.cftc.gov/LawRegulation/index.htm
