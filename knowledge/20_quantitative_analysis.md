# 20. Quantitative Analysis

## 1. Introduction
Quantitative analysis applies probability theory, statistics, linear algebra, and time-series econometrics to test market hypotheses objectively, measure edge, and avoid cognitive biases.

## 2. Complete Concept Explanation
Key quantitative pillars in trading:
- **Return Distributions**: Financial returns are **not** normally distributed; they exhibit **fat tails** (excess kurtosis $> 3$) and **negative skewness** (crashes happen faster than rallies).
- **Stationarity**: Prices are non-stationary (random walks with drift); returns, log-returns, and spread z-scores are closer to stationary, making them suitable for statistical modeling.
- **Correlation vs. Cointegration**: Correlation measures short-term co-movement of returns; cointegration measures whether a linear combination of two non-stationary price series stays bounded around a mean over time.
- **Hypothesis Testing & Multiple Testing Bias**: Testing 100 parameter combinations at $\alpha = 0.05$ expects ~5 false positives purely by chance.

## 3. How the Concept Works
1. Formulate a falsifiable hypothesis (e.g., "20-day breakout outperforms buy-and-hold on a risk-adjusted basis").
2. Transform price series to returns/volatility-normalized features.
3. Evaluate statistical significance ($t$-statistic, $p$-value) while adjusting for multiple trials (e.g., Bonferroni or Deflated Sharpe Ratio).

## 4. Mathematical Formulas
- **Sample Mean, Volatility (Annualized), Skewness, Excess Kurtosis**:
  $$\sigma_{\text{annual}} = \sigma_{\text{daily}} \times \sqrt{252} \quad (\text{365 for 24/7 crypto})$$
- **Pearson Correlation**:
  $$\rho_{X,Y} = \frac{\text{Cov}(X, Y)}{\sigma_X \sigma_Y}$$
- **Information Ratio / Sharpe $t$-Statistic (Approx.)**:
  $$t \approx \text{SR} \times \sqrt{T_{\text{years}}}$$
  Example: A strategy with $\text{SR} = 1.0$ needs ~4 years of data ($T=4$) to reach $t \approx 2.0$ ($p \approx 0.05$).

## 5. Realistic Examples
- **Fat-Tail Surprise**: Under a normal distribution, a $-5\sigma$ daily equity drop should occur once every ~14,000 years; in real markets, $-5\sigma$ events happen multiple times per decade (1987, 2008, 2020). Models assuming Gaussian tails severely underestimate Value at Risk (VaR).

## 6. Practical Applications
- Computing annualized volatility, correlation matrices, and $t$-statistics in Layer 2 `analysis/` and research notebooks.
- Using non-parametric or fat-tailed risk measures (Expected Shortfall / CVaR) alongside VaR.

## 7. Entry and Exit Considerations
- Use $z$-score thresholds for mean-reversion models only when stationarity (e.g., Augmented Dickey-Fuller test) holds.

## 8. Advantages
- Replaces subjective storytelling with falsifiable, reproducible statistical evidence.

## 9. Disadvantages
- Financial data is non-stationary and sample sizes for rare regimes (crises) are small.

## 10. Common Mistakes
- Assuming financial returns are Gaussian (normally distributed).
- Running hundreds of backtests and reporting only the best $p$-value without multiple-testing correction.

## 11. Limitations
- Historical correlations break down abruptly during systemic liquidity shocks ("correlations go to 1 in a crash").

## 12. When Not to Use It
- Do not trust statistical estimates derived from fewer than 30–50 independent trades or short single-regime samples.

## 13. How AI Should Interpret It
- Always check sample size, annualization convention (252 vs. 365), and tail risk when interpreting quantitative metrics.
- Flag multiple-testing risk whenever multiple parameter sets are compared.

## 14. Related Concepts
- [15. Advanced Trading Models](15_advanced_trading_models.md)
- [21. Backtesting](21_backtesting.md)
- [22. Performance Evaluation](22_performance_evaluation.md)

## 15. Research Sources
- NIST / SEMATECH e-Handbook of Statistical Methods — Time Series & Hypothesis Testing: https://www.itl.nist.gov/div898/handbook/
- Marcos López de Prado — Deflated Sharpe Ratio & Multiple Testing in Finance: https://papers.ssrn.com/sol3/cf_dev/AbsByAuth.cfm?per_id=434076
