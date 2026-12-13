# 17. Risk Management

## 1. Introduction
Risk management is the primary determinant of long-term survival in trading. While entries and indicators receive most of the attention, mathematical ruin prevention—capping per-trade loss, daily drawdown, correlated exposure, and tail risk—is what separates durable systems from blown accounts.

## 2. Complete Concept Explanation
Core risk controls (enforced in TradeMind AI via `RiskSettings`):
- **Per-Trade Risk Cap (`max_risk_per_trade_pct`)**: Typically 0.25%–1.0% of total account equity risked to the stop-loss.
- **Daily / Weekly Loss Limit (`max_daily_loss_pct`)**: Circuit breaker (e.g., 3% daily) that halts new entries to prevent tilt or regime-mismatch spirals.
- **Mandatory Stop-Loss (`require_stop_loss`)**: Every directional position must have an explicit invalidation price.
- **Correlation & Concentration Caps (`max_open_positions`)**: Limiting simultaneous exposure to correlated assets (e.g., `BTC` + `ETH` + `SOL`, or `EUR/USD` + `GBP/USD`).

## 3. How the Concept Works
1. Determine account equity $E$ and maximum allowed risk fraction $r$ (e.g., $1\%$).
2. Compute stop distance $|P_{\text{entry}} - P_{\text{stop}}|$ from market structure or ATR.
3. Size the position so that hitting the stop-loss loses at most $E \times r$ (before gap/slippage).
4. Aggregate open risk across all active positions before approving any new `OrderRequest`.

## 4. Mathematical Formulas
- **Fixed-Fractional Position Size**:
  $$Q = \frac{E \times r}{|P_{\text{entry}} - P_{\text{stop}}| \times M}$$
  Where $E$ is account equity, $r$ is risk fraction, and $M$ is contract multiplier ($M=1$ for spot equities/crypto).
- **Drawdown Recovery Asymmetry**:
  $$\text{Required Gain to Recover} = \frac{DD}{1 - DD}$$
  A 20% drawdown requires a 25% gain to recover; a 50% drawdown requires 100%; a 90% drawdown requires 900%.
- **Risk of Ruin (Simplified Symmetric Approximation)**:
  $$\text{RoR} \approx \left(\frac{1 - E_{\text{edge}}}{1 + E_{\text{edge}}}\right)^{U}$$
  Where $U$ is the number of equal-risk units in the bankroll; smaller $r$ increases $U$ and drives RoR toward zero for positive-edge systems.

## 5. Realistic Examples
- **Equity Sizing**: Account = \$100,000, $r = 1\%$ (\$1,000 max risk). Entry = \$50.00, Stop = \$48.00 (\$2.00 risk/share). Position size = $\$1{,}000 / \$2.00 = 500$ shares (\$25,000 notional, 25% of equity). If stopped out, loss is \$1,000 (1%).

## 6. Practical Applications
- Hard-coding pre-trade risk gates in Layer 3 (`RiskLimitExceededError`) so no oversized or stop-less order can reach execution.
- Modeling overnight gap risk on equities/futures by keeping total notional leverage conservative.

## 7. Entry and Exit Considerations
- Never move a stop-loss *further* from entry once a trade is live.
- Reduce position size by 50% during drawdowns exceeding a predefined threshold (e.g., -5% from equity peak).

## 8. Advantages
- Prevents catastrophic single-trade or single-day losses.
- Keeps emotional decision-making in check because losses are pre-defined and survivable.

## 9. Disadvantages
- Tight risk caps limit upside during winning streaks compared to aggressive leverage—by design.

## 10. Common Mistakes
- Confusing **notional exposure** with **actual dollar risk** (e.g., risking 1% vs. putting 1% of account in a trade).
- Ignoring **gap risk**: a stop-loss at \$48.00 does not guarantee a \$48.00 fill if a stock gaps from \$50.00 to \$40.00 overnight.

## 11. Limitations
- Stop-losses are market triggers (per SEC Investor.gov) and are subject to slippage during flash crashes, halts, or news gaps.

## 12. When Not to Use It
- Risk management is **always** mandatory; there is no market regime where removing risk limits is justified.

## 13. How AI Should Interpret It
- Enforce `RiskSettings` as non-negotiable hard constraints, never soft suggestions.
- Refuse to generate executable order quantities if stop-loss is missing or if `risk_reward_ratio < min_risk_reward_ratio`.

## 14. Related Concepts
- [18. Money Management](18_money_management.md)
- [19. Trade Execution](19_trade_execution.md)
- [24. Portfolio Management and Monitoring](24_portfolio_management_and_monitoring.md)

## 15. Research Sources
- SEC Investor.gov — Stop Orders & Execution Risk: https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work/types-orders
- CFTC — Risk Disclosure & Leverage Warnings: https://www.cftc.gov/LearnAndProtect/AdvisoriesAndArticles/index.htm
- CME Group — Risk Management & Margin Concepts: https://www.cmegroup.com/education/courses/introduction-to-futures.html
