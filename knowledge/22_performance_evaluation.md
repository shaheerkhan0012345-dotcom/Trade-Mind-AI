# 22. Performance Evaluation

## 1. Introduction
Performance evaluation measures whether a trading strategy or portfolio generates genuine risk-adjusted alpha rather than disguised beta, leverage, or tail-risk exposure.

## 2. Complete Concept Explanation
Evaluating a track record requires looking beyond raw cumulative return:
- **Risk-Adjusted Return Ratios**: Sharpe Ratio (total volatility), Sortino Ratio (downside volatility only), Calmar Ratio (return over maximum drawdown).
- **Drawdown Metrics**: Maximum Drawdown (MDD) and Drawdown Duration (time to recover to a new equity high).
- **Trade-Level Metrics**: Profit Factor, Win Rate, Average Win / Average Loss (Payoff Ratio), and Expectancy.

## 3. How the Concept Works
1. Compute periodic portfolio returns (daily or trade-by-trade) net of all commissions, spreads, and financing/funding fees.
2. Benchmark returns against a relevant passive alternative (e.g., `SPY` for US equities, risk-free Treasury yield $R_f$).
3. Inspect return distribution (skewness, kurtosis) and worst-case drawdown duration to verify psychological and capital survivability.

## 4. Mathematical Formulas
- **Sharpe Ratio (Annualized)**:
  $$\text{Sharpe} = \frac{\mathbb{E}[R_p - R_f]}{\sigma_p} \times \sqrt{N}$$
  Where $N = 252$ for daily equity returns ($365$ for 24/7 crypto).
- **Sortino Ratio**:
  $$\text{Sortino} = \frac{\mathbb{E}[R_p - R_f]}{\sigma_{\text{downside}}}, \quad \sigma_{\text{downside}} = \sqrt{\frac{1}{T}\sum_{t=1}^{T} \min(0,\ R_{p,t} - R_{\text{MAR}})^2}$$
- **Maximum Drawdown (MDD)**:
  $$\text{MDD} = \max_{t \in [0, T]} \left( \frac{\text{Peak}_t - \text{Equity}_t}{\text{Peak}_t} \right), \quad \text{Peak}_t = \max_{s \le t} \text{Equity}_s$$
- **Calmar Ratio & Profit Factor**:
  $$\text{Calmar} = \frac{\text{CAGR}}{\text{MDD}}, \quad \text{Profit Factor} = \frac{\sum \text{Gross Profits}}{\sum |\text{Gross Losses}|}$$

## 5. Realistic Examples
- **High Sharpe, Hidden Tail Risk**: A short-volatility strategy earns 15% per year with a 2.5 Sharpe for three years, then suffers a -65% drawdown in a single volatility spike. Inspecting skewness, MDD, and tail loss exposes the fragility masked by short-window Sharpe.

## 6. Practical Applications
- Generating standardized performance scorecards from `TradeMonitor` and `PaperTradingEngine` logs.
- Comparing live/paper execution metrics against backtest expectations to detect strategy decay.

## 7. Entry and Exit Considerations
- Pause or reduce allocation to a strategy if live drawdown exceeds $1.5\times$ or $2.0\times$ its historical out-of-sample maximum drawdown, or if rolling profit factor drops below $1.0$ over a statistically meaningful trade count.

## 8. Advantages
- Prevents mistaking lucky high-beta or leveraged runs for skill.

## 9. Disadvantages
- Sharpe Ratio penalizes upside volatility equally with downside volatility (solved partially by Sortino).

## 10. Common Mistakes
- Reporting **gross** returns before fees, slippage, and funding costs.
- Evaluating a strategy on a 2-week winning streak with 8 trades.

## 11. Limitations
- Ratios computed on short histories have wide confidence intervals and can flip sign with one outlier loss.

## 12. When Not to Use It
- Do not rely solely on Sharpe Ratio for asymmetric strategies (options selling, tail-hedging); always pair with Sortino, MDD, and skewness.

## 13. How AI Should Interpret It
- Always report net-of-cost metrics, sample size ($N$ trades / $T$ days), Sharpe, Sortino, and Maximum Drawdown together—never cherry-pick a single flattering metric.

## 14. Related Concepts
- [18. Money Management](18_money_management.md)
- [20. Quantitative Analysis](20_quantitative_analysis.md)
- [21. Backtesting](21_backtesting.md)

## 15. Research Sources
- CFA Institute — Performance Evaluation & Risk-Adjusted Return Measures: https://www.cfainstitute.org/
- QuantStats / Quantitative Finance Standards — Sharpe, Sortino & Drawdown Definitions: https://github.com/ranaroussi/quantstats
