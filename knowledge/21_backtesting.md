# 21. Backtesting

## 1. Introduction
Backtesting simulates a trading strategy on historical data to estimate its risk-return profile before risking capital. Done poorly, backtesting is a dangerous illusion factory; done rigorously, it falsifies weak ideas cheaply.

## 2. Complete Concept Explanation
The five classic backtesting biases:
1. **Look-Ahead Bias**: Using future information not available at the decision timestamp (e.g., entering on bar $t$'s open using bar $t$'s close).
2. **Survivorship Bias**: Testing only on currently listed stocks while omitting delisted/bankrupt companies, artificially inflating historical returns.
3. **Overfitting (Curve Fitting)**: Tuning parameters until the model memorizes historical noise rather than capturing a structural edge.
4. **Unrealistic Execution Assumptions**: Ignoring bid-ask spreads, commissions, slippage, short-borrow fees, and partial fills.
5. **Data-Snooping / Selection Bias**: Testing 1,000 variants and reporting only the winner.

## 3. How the Concept Works
1. **Split Data Properly**: Use In-Sample (IS) for discovery, Out-of-Sample (OOS) for validation, or **Walk-Forward Optimization** (rolling train/test windows).
2. **Enforce Causal Event-Driven Simulation**: Process bars chronologically; orders generated at bar $t$ close can only fill at bar $t+1$ open (or later).
3. **Apply Realistic Friction**: Deduct spread, commission, and volatility-scaled slippage on every fill.
4. **Stress-Test Parameters**: Check whether nearby parameters (e.g., EMA 18, 20, 22) perform similarly; a sharp "spike" at one parameter value signals overfitting.

## 4. Mathematical Formulas
- **Deflated Sharpe Ratio (DSR) Concept**:
  $$\text{DSR} = \Phi\left(\frac{(\widehat{\text{SR}} - \text{SR}_0) \sqrt{T - 1}}{\sqrt{1 - \hat{\gamma}_3 \widehat{\text{SR}} + \frac{\hat{\gamma}_4 - 1}{4} \widehat{\text{SR}}^2}}\right)$$
  Where $\text{SR}_0$ increases with the number of independent trials $N$ tested, $\hat{\gamma}_3$ is skewness, $\hat{\gamma}_4$ is kurtosis, and $\Phi$ is the standard normal CDF.

## 5. Realistic Examples
- **Look-Ahead Trap**: A backtest computes daily VWAP across the *entire* day and buys whenever morning price is below full-day VWAP. In live trading, full-day VWAP is unknown at 10:00 a.m. ET—the backtest collapses in production.

## 6. Practical Applications
- Validating Layer 2 strategies in `PaperTradingEngine` / historical simulator before paper or live deployment.
- Running sensitivity sweeps (2× fees, 2× slippage) to ensure edge survives real-world friction.

## 7. Entry and Exit Considerations
- Always model fills conservatively (buy at ask/next open + slippage, sell at bid/next open - slippage).

## 8. Advantages
- Rapidly rejects flawed hypotheses without losing real capital.

## 9. Disadvantages
- Cannot replicate live psychological pressure or future unprecedented market regimes.

## 10. Common Mistakes
- Re-optimizing on the same OOS test set repeatedly until it "passes" (which turns OOS into IS).
- Using unadjusted price series that ignore stock splits or dividends.

## 11. Limitations
- Even a clean, unbiased backtest only measures *historical* performance; structural market changes can still invalidate an edge.

## 12. When Not to Use It
- Never trust a backtest with fewer than 30–100 trades, zero transaction costs, or missing delisted/survivorship data.

## 13. How AI Should Interpret It
- Audit every backtest claim for look-ahead bias, survivorship bias, transaction costs, and out-of-sample validation before treating results as credible.

## 14. Related Concepts
- [14. Trading Strategy Library](14_trading_strategy_library.md)
- [20. Quantitative Analysis](20_quantitative_analysis.md)
- [22. Performance Evaluation](22_performance_evaluation.md)

## 15. Research Sources
- Bailey, Borwein, López de Prado, Zhu — *Pseudo-Mathematics and Financial Charlatanism: The Effects of Backtest Overfitting*: https://www.ams.org/notices/201405/rnoti-p458.pdf
- QuantConnect / Lean — Backtesting Biases & Reality Modeling: https://www.quantconnect.com/docs/v2/writing-algorithms/reality-modeling/key-concepts
