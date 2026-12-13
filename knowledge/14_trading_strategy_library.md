# 14. Trading Strategy Library

## 1. Introduction
A trading strategy is a repeatable, rule-based decision framework specifying market universe, regime preconditions, entry triggers, stop-loss placement, profit targets, and position sizing. No single strategy works in all market regimes.

## 2. Complete Concept Explanation
Core strategy archetypes:
1. **Trend Following**: Captures sustained directional moves (e.g., moving average trend filters, Donchian channel breakouts). Low-to-moderate win rate (35%–45%), high reward-to-risk winners.
2. **Mean Reversion**: Fades short-term price extensions back toward equilibrium (e.g., Bollinger Band / VWAP extremes in ranging markets). High win rate (60%–75%), vulnerable to sudden trend breakouts.
3. **Breakout / Volatility Expansion**: Enters when price escapes tight consolidation (e.g., Opening Range Breakout, volatility squeeze).
4. **Pullback / Continuation**: Enters established trends on temporary retracements to support, EMAs, or VWAP.
5. **Carry / Relative Value**: Captures yield differentials (FX carry) or spread convergence (pairs trading).

## 3. How the Concept Works
1. **Regime Classification First**: Layer 2 `MarketAnalyzer` classifies `MarketRegime` (`TRENDING_UP`, `TRENDING_DOWN`, `RANGING`, `HIGH_VOLATILITY`).
2. **Strategy Selection**: `StrategySelector` maps the active regime to compatible strategies (e.g., Trend Following / Pullback in trending regimes; Mean Reversion in ranging regimes).
3. **Parameterization & Risk**: Apply explicit stop-loss and take-profit rules suited to the strategy's payoff distribution.

## 4. Mathematical Formulas
- **Strategy Expectancy (Per Trade, in Currency or R-Multiples)**:
  $$E = (W \times \bar{R}_{\text{win}}) - (L \times \bar{R}_{\text{loss}})$$
  Where $W$ is win rate, $L = 1 - W$ is loss rate, $\bar{R}_{\text{win}}$ is average win, and $\bar{R}_{\text{loss}}$ is average loss.
- **Breakeven Win Rate for a Given Reward-to-Risk Ratio ($RR$)**:
  $$W_{\text{breakeven}} = \frac{1}{1 + RR}$$
  Example: At $RR = 2.0$, breakeven win rate is $1 / 3 = 33.3\%$ (before fees/slippage).

## 5. Realistic Examples
- **Regime Mismatch Failure**: Applying a Bollinger Band mean-reversion short strategy during a strong `TRENDING_UP` breakout results in repeated stop-outs as price "walks the upper band." Switching to a pullback-long strategy aligns with the regime.

## 6. Practical Applications
- Building a diversified portfolio of uncorrelated strategies (e.g., combining trend-following and mean-reversion) to smooth equity curves.
- Implementing modular strategy classes in `src/trademind/intelligence/strategy/`.

## 7. Entry and Exit Considerations
- **Trend / Breakout**: Use momentum/breakout stops and trailing exits (e.g., ATR trail or prior swing low) to let winners run.
- **Mean Reversion**: Use fixed, tight invalidation stops (in case a range breaks into a trend) and take profits at the mean (SMA/VWAP).

## 8. Advantages
- Eliminates ad-hoc "gut feel" trading by pairing each market regime with an explicit playbook.

## 9. Disadvantages
- Every strategy experiences drawdown periods when market regimes transition.

## 10. Common Mistakes
- Abandoning a trend-following strategy after 4 consecutive small losses (normal for a 40% win-rate system) right before a large trend arrives.
- Trading mean-reversion without a hard stop-loss.

## 11. Limitations
- Strategy edges decay over time as market participants adapt and crowd similar signals.

## 12. When Not to Use It
- Do not deploy a strategy in a market regime it was not designed for (e.g., trend-following in low-volatility range chop).

## 13. How AI Should Interpret It
- Always match strategy type to `MarketRegime` before generating a `TradeSignal`.
- Report expected payoff profile (win rate vs. R:R) transparently; never imply any strategy wins 100% of the time.

## 14. Related Concepts
- [07. Technical Indicators](07_technical_indicators.md)
- [15. Advanced Trading Models](15_advanced_trading_models.md)
- [16. Trading Setup Recognition](16_trading_setup_recognition.md)
- [21. Backtesting](21_backtesting.md)

## 15. Research Sources
- CME Group — Developing a Trading Plan & Strategy Types: https://www.cmegroup.com/education/courses/technical-analysis.html
- CFA Institute — Systematic & Quantitative Equity/Macro Strategies Overview: https://www.cfainstitute.org/
