# 16. Trading Setup Recognition

## 1. Introduction
Trading setup recognition is the structured process of translating abstract market analysis into concrete, actionable trade candidates that meet predefined multi-factor confluence, risk-reward, and invalidation criteria.

## 2. Complete Concept Explanation
A valid trading setup is **not** a single indicator crossover or candle pattern; it is a **complete trade specification** consisting of:
1. **Context / Regime**: Higher-timeframe bias and current `MarketRegime`.
2. **Location**: Key structural level (support/resistance, VWAP, FVG, Value Area boundary).
3. **Trigger**: Objective confirmation event (candle close, breakout + volume, sweep + reclaim).
4. **Invalidation (Stop-Loss)**: Exact price where the setup thesis is proven wrong.
5. **Target(s) & Risk-Reward**: Realistic profit objective yielding $\text{R:R} \ge 1.5$ (per `RiskSettings.min_risk_reward_ratio`).

## 3. How the Concept Works
1. **Screen**: Filter universe for liquidity, volatility, and absence of imminent Tier-1 calendar blackouts.
2. **Score Confluence**: Evaluate alignment across HTF trend, key level, momentum/volume, and macro/news context.
3. **Construct `TradeSignal`**: Compute `entry_price`, `stop_loss`, `take_profit`, `risk_reward_ratio`, `confidence`, and `invalidation_reason`.
4. **Reject Incomplete Setups**: If any required field is missing or R:R falls below minimum threshold, output `NEUTRAL` / no trade.

## 4. Mathematical Formulas
- **Risk-Reward Ratio ($RR$)**:
  $$RR_{\text{long}} = \frac{P_{\text{target}} - P_{\text{entry}}}{P_{\text{entry}} - P_{\text{stop}}}, \quad RR_{\text{short}} = \frac{P_{\text{entry}} - P_{\text{target}}}{P_{\text{stop}} - P_{\text{entry}}}$$
- **Weighted Confluence Score (Example)**:
  $$C_{\text{total}} = \sum_{i=1}^{k} w_i \cdot s_i, \quad \sum w_i = 1, \quad s_i \in [0, 1]$$

## 5. Realistic Examples
- **Qualified Setup**: `AAPL` is in a Daily uptrend (`TRENDING_UP`), pulls back to 50-EMA + prior breakout support at \$220.00, prints a 1H bullish engulfing on 1.4× volume, with no earnings or FOMC within 48 hours. Entry \$220.50, Stop \$218.00 (\$2.50 risk), Target \$226.50 (\$6.00 reward) $\rightarrow RR = 2.40$.
- **Rejected Setup**: Same candle pattern occurs directly beneath major weekly resistance at \$222.00; R:R to resistance is only $1.50 / 2.50 = 0.60 < 1.50$, so the setup is rejected.

## 6. Practical Applications
- Standardizing `SignalGenerator` outputs in Layer 2 (`src/trademind/intelligence/signals/`).
- Preventing impulsive, low-R:R "boredom trades."

## 7. Entry and Exit Considerations
- Never widen a stop-loss *after* entry just to avoid getting stopped out; if the invalidation level is hit, exit.
- Only enter if the target is reachable *before* hitting an opposing major HTF obstacle.

## 8. Advantages
- Forces discipline, completeness, and auditability on every trade idea.
- Directly maps to TradeMind AI's `TradeSignal` Pydantic contract.

## 9. Disadvantages
- Strict confluence filters reduce trade frequency, which can feel slow during quiet markets.

## 10. Common Mistakes
- Forcing a setup by arbitrarily moving the take-profit target further away on paper just to pass the $RR \ge 1.5$ check.
- Ignoring conflicting signals (e.g., high-impact news in 10 minutes).

## 11. Limitations
- High confluence score does not guarantee a winning trade; it only improves structural and payoff alignment.

## 12. When Not to Use It
- Do not force setup recognition when market structure is unclear (`MarketRegime.UNKNOWN`) or data is stale/incomplete.

## 13. How AI Should Interpret It
- "No setup" (`None` / `NEUTRAL`) is a valid, high-value output when conditions are poor.
- Every emitted `TradeSignal` must pass mathematical R:R validation and carry a concrete `invalidation_reason`.

## 14. Related Concepts
- [06. Price Action](06_price_action.md)
- [14. Trading Strategy Library](14_trading_strategy_library.md)
- [17. Risk Management](17_risk_management.md)

## 15. Research Sources
- CME Group — Risk-Reward & Trade Planning Principles: https://www.cmegroup.com/education/courses/technical-analysis.html
- SEC Investor.gov — Order Types & Stop-Loss Mechanics: https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work/types-orders
