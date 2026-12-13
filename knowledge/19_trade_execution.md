# 19. Trade Execution

## 1. Introduction
Trade execution is the operational bridge between a validated `TradeSignal` and a filled position in the market. Poor execution—excessive slippage, wrong order types, or routing during illiquid windows—can turn a profitable Layer 2 strategy into a net loser in Layer 3.

## 2. Complete Concept Explanation
Per **SEC Investor.gov**, core order types carry distinct trade-offs:
- **Market Order**: Executes immediately at the best available price. Guarantees execution (in liquid markets), **not** price.
- **Limit Order**: Executes only at the specified limit price or better. Guarantees price, **not** execution.
- **Stop Order (Stop-Loss)**: Dormant until the stop price is reached, then becomes a **market order**. Execution price is not guaranteed during gaps or fast markets.
- **Stop-Limit Order**: Becomes a **limit order** once triggered; prevents bad fills during gaps, but risks **non-execution** if price blows past the limit.
- **Time-in-Force**: `DAY`, `GTC` (Good-Til-Canceled), `IOC` (Immediate-or-Cancel), `FOK` (Fill-or-Kill).

## 3. How the Concept Works
1. Pre-trade risk gate verifies authorization (`paper` vs. `live`), symbol validity, stop-loss presence, and risk limits.
2. Order is routed to `PaperTradingEngine` or `BrokerAdapter`.
3. Execution quality is measured by **implementation shortfall** (difference between decision price and actual average fill price, plus fees).

## 4. Mathematical Formulas
- **Slippage (Basis Points)**:
  $$\text{Slippage (bps)} = \frac{P_{\text{fill}} - P_{\text{expected}}}{P_{\text{expected}}} \times 10{,}000 \quad (\text{for buys})$$
- **Implementation Shortfall**:
  $$\text{IS} = (P_{\text{fill}} - P_{\text{decision}}) \times Q + \text{Fees}$$

## 5. Realistic Examples
- **Stop vs. Stop-Limit in a Gap**: A stock closes at \$100; a trader holds a stop-loss at \$97. Bad news hits overnight and the stock opens at \$90. A standard **stop order** fills near \$90; a **stop-limit** at \$97/\$96.50 fails to fill at all, leaving the trader exposed if price continues to \$80.

## 6. Practical Applications
- Using limit orders for passive entries at structural levels and market/stop orders for urgent exits/invalidations.
- Splitting large institutional-sized orders via TWAP/VWAP slicing to minimize market impact.

## 7. Entry and Exit Considerations
- Prefer limit orders on entries when spread > 5 bps; accept market/stop orders on stop-losses where guaranteed exit outweighs a few ticks of slippage.
- Avoid submitting market orders in the first 1–2 minutes after equity market open or major news releases.

## 8. Advantages
- Proper order-type selection directly preserves strategy expectancy.

## 9. Disadvantages
- Limit orders suffer from **adverse selection**: they fill easily when price is crashing through your level and often miss when price bounces immediately.

## 10. Common Mistakes
- Using stop-limit orders for hard protective stop-losses in gap-prone equities without understanding non-fill risk.
- Ignoring maker vs. taker fee tiers on crypto exchanges.

## 11. Limitations
- Retail execution depends on broker smart-order-routing (SOR), payment for order flow (PFOF) policies, and exchange latency.

## 12. When Not to Use It
- Never submit live orders (`TRADEMIND_EXECUTION__MODE=live`) without first validating order routing, symbol precision, and risk gates in paper mode.

## 13. How AI Should Interpret It
- Default to `paper` execution; require explicit user confirmation and `live_trading_enabled=true` before any live routing.
- Specify `OrderType` explicitly (`MARKET`, `LIMIT`, `STOP`, `STOP_LIMIT`) with clear rationale.

## 14. Related Concepts
- [01. Financial Market Fundamentals](01_financial_market_fundamentals.md)
- [17. Risk Management](17_risk_management.md)
- [24. Portfolio Management and Monitoring](24_portfolio_management_and_monitoring.md)

## 15. Research Sources
- SEC Investor.gov — Types of Orders (Market, Limit, Stop, Stop-Limit): https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work/types-orders
- SEC Investor.gov — Trade Execution & Routing Quality: https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work/trade-execution
