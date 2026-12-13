# 02. Cryptocurrency Markets

## 1. Introduction
Cryptocurrency markets operate 24/7/365 across centralized exchanges (CEXs), decentralized exchanges (DEXs), and derivatives venues. Unlike traditional equities, crypto markets feature continuous trading, fragmented liquidity across hundreds of venues, smart-contract-based Automated Market Makers (AMMs), and perpetual futures anchored by funding rates.

## 2. Complete Concept Explanation
- **Spot Markets (CEX vs. DEX)**: Centralized exchanges (e.g., Coinbase, Binance) match orders via a central limit order book (CLOB) off-chain. Decentralized exchanges (e.g., Uniswap) execute trades on-chain against liquidity pools using smart contracts.
- **Perpetual Futures ("Perps")**: Derivative contracts with no expiration date that allow leveraged long or short exposure. Because they never settle at a maturity date, exchanges use a **funding rate** to keep the perpetual contract price tethered to the spot index price.
- **Stablecoins & Quote Assets**: Most crypto volume is quoted against USD-pegged stablecoins (e.g., USDT, USDC) rather than fiat USD directly, introducing stablecoin de-peg and counterparty considerations.

## 3. How the Concept Works
1. **Order Book Matching (CEX)**: Makers post limit orders that add depth; takers submit market/crossing orders that remove liquidity.
2. **Automated Market Makers (DEX)**: Liquidity providers (LPs) deposit token pairs $(X, Y)$ into a smart contract pool. Traders swap against the pool, shifting the ratio and incurring a pool fee plus gas fees.
3. **Perpetual Funding Mechanism**: Periodically (typically every 8 hours or 1 hour depending on the venue), longs pay shorts when the funding rate is positive (perp trading at a premium to spot), and shorts pay longs when negative (perp trading at a discount).

## 4. Mathematical Formulas
- **Constant Product AMM Invariant**:
  $$x \cdot y = k$$
  Where $x$ and $y$ are token reserves and $k$ is constant (excluding fees). For an input $\Delta x$ (after fee $\gamma$), the output $\Delta y$ is:
  $$\Delta y = \frac{y \cdot \Delta x \cdot (1 - \gamma)}{x + \Delta x \cdot (1 - \gamma)}$$
- **Perpetual Funding Payment**:
  $$\text{Funding Payment} = \text{Position Notional Value} \times \text{Funding Rate}$$
- **Approximate Cross-Margin Liquidation Threshold (Simplified)**:
  $$\text{Max Adverse Move} \approx \frac{1}{\text{Leverage}} - \text{Maintenance Margin Rate}$$

## 5. Realistic Examples
- **Funding Rate Squeeze**: Bitcoin perpetuals trade at \$95,400 while spot index is \$95,000, pushing the 8-hour funding rate to $+0.05\%$ ($\approx 54.75\%$ annualized). Longs pay \$50 per \$100,000 notional every 8 hours, creating carry pressure that can trigger long liquidations if spot stalls.
- **AMM Slippage**: Swapping \$500,000 in a \$2,000,000 constant-product pool moves the pool ratio significantly, causing high price impact compared to a deep CEX order book.

## 6. Practical Applications
- Monitoring funding rates and open interest alongside spot price to gauge crowded leveraged positioning.
- Routing large spot orders through deep CEX books or aggregators while accounting for gas, fees, and slippage.
- Using 24/7 volatility awareness (weekend thin-book moves often mean-revert or gap CME crypto futures on Sunday evening).

## 7. Entry and Exit Considerations
- Account for **funding intervals** when holding perpetual positions across multiple days.
- Place stop-losses beyond obvious liquidation clusters when possible, and size positions for 24/7 gap/wick risk.

## 8. Advantages
- Continuous 24/7 price discovery and global accessibility.
- Transparent on-chain data (pool reserves, wallet flows, open interest, funding rates).

## 9. Disadvantages
- High volatility, fragmented liquidity across venues, and exchange/smart-contract counterparty risks.
- Weekend and off-peak liquidity drops amplify wicks and cascading liquidations.

## 10. Common Mistakes
- Using high leverage (e.g., 20x–50x) without realizing maintenance margin and fees leave almost zero room for normal volatility.
- Ignoring the difference between **mark price** (used for liquidations) and **last traded price**.

## 11. Limitations
- On-chain metrics and exchange-reported volumes can be distorted by wash trading on unregulated venues or internal wallet reshuffling.

## 12. When Not to Use It
- Avoid trading illiquid altcoins or thin DEX pools with market orders, and avoid holding high-leverage perps into major macro releases or network congestion spikes.

## 13. How AI Should Interpret It
- Distinguish spot vs. perpetual futures explicitly; always check funding rate, open interest, and liquidity depth before evaluating a crypto setup.
- Never extrapolate traditional equity market hours (9:30–16:00 ET) to crypto; treat crypto as continuous 24/7 with weekend liquidity regimes.

## 14. Related Concepts
- [01. Financial Market Fundamentals](01_financial_market_fundamentals.md)
- [10. Volume and Order Flow](10_volume_and_order_flow.md)
- [17. Risk Management](17_risk_management.md)
- [25. Trading Regulations](25_trading_regulations.md)

## 15. Research Sources
- Binance Academy — What Is a Funding Rate?: https://academy.binance.com/en/articles/what-are-funding-rates-in-crypto-futures
- Binance Academy — Automated Market Makers (AMMs): https://academy.binance.com/en/articles/what-is-an-automated-market-maker-amm
- Coinbase Learn — Perpetual Futures Explained: https://www.coinbase.com/learn/advanced-trading/what-are-perpetual-futures
