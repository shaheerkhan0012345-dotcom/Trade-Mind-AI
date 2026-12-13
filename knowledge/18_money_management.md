# 18. Money Management

## 1. Introduction
While risk management focuses on protecting capital from ruin, money management (capital allocation and position sizing) determines how capital is scaled across trades and strategies to optimize long-term geometric growth while keeping drawdowns tolerable.

## 2. Complete Concept Explanation
Key money-management models:
- **Fixed Fractional Sizing**: Risk a constant percentage $r$ of current equity per trade (compounding on wins, de-leveraging automatically on losses).
- **Volatility-Normalized Sizing (ATR Sizing)**: Adjust position size inversely to asset volatility so a volatile crypto pair and a calm blue-chip stock carry identical dollar risk.
- **Kelly Criterion & Fractional Kelly**: Mathematical growth-optimal bet sizing based on win probability $p$ and payoff odds $b$. Because full Kelly produces severe drawdowns, practitioners use **Half-Kelly** or **Quarter-Kelly**.
- **Anti-Martingale vs. Martingale**: Increasing size as equity grows (anti-martingale) is sound; doubling down after losses (martingale) guarantees eventual ruin on finite capital.

## 3. How the Concept Works
1. Estimate strategy win rate $p$ and average win/loss ratio $b$ from out-of-sample data.
2. Compute theoretical Kelly fraction $f^*$, then apply a conservative safety multiplier (e.g., $0.25 \times f^*$) or cap at `max_risk_per_trade_pct`.
3. Recalculate sizing dynamically as account equity updates.

## 4. Mathematical Formulas
- **Kelly Criterion (Binary Outcome)**:
  $$f^* = \frac{p \cdot b - q}{b} = p - \frac{q}{b}, \quad q = 1 - p$$
  Example: $p = 0.45$, $b = 2.0$ (2:1 payoff): $f^* = 0.45 - \frac{0.55}{2.0} = 0.175$ (17.5% of bankroll—way too volatile for raw trading; Quarter-Kelly $\approx 4.4\%$, or capped at 1%–2% risk).
- **Continuous Kelly (Mean-Variance Approximation)**:
  $$f^* = \frac{\mu - r_f}{\sigma^2}$$
- **Geometric Growth Rate vs. Arithmetic Return**:
  $$g \approx \mu - \frac{\sigma^2}{2}$$
  Demonstrates **volatility drag**: higher variance $\sigma^2$ directly reduces compounded wealth.

## 5. Realistic Examples
- **Martingale Trap**: A trader risks \$100, loses, then doubles to \$200, \$400, \$800, \$1,600, \$3,200. A routine 8-loss streak requires risking \$25,600 just to recover the original \$100.

## 6. Practical Applications
- Comparing fixed-fractional (1% risk) vs. volatility-adjusted sizing in `PaperTradingEngine`.
- Capping leverage so volatility drag does not erode compounded returns.

## 7. Entry and Exit Considerations
- Scale out (partial profit-taking) only when supported by backtested expectancy; otherwise, trailing stops often outperform arbitrary partial exits.
- Never average down into a losing trade outside a pre-planned, bounded scale-in grid with a hard total-risk stop.

## 8. Advantages
- Maximizes long-term compounding efficiency without over-betting.
- Automatically scales down during drawdowns (fixed fractional).

## 9. Disadvantages
- Kelly inputs ($p$, $b$) are estimates subject to estimation error; overestimating edge leads to over-betting.

## 10. Common Mistakes
- Using **Full Kelly** with noisy backtest win rates.
- Using **Martingale** ("doubling down to get back to breakeven").

## 11. Limitations
- Kelly assumes independent, identically distributed (i.i.d.) bets and known probabilities—conditions rarely exact in non-stationary markets.

## 12. When Not to Use It
- Never use Kelly sizing on an unvalidated strategy or one with negative expectancy ($p \cdot b - q \le 0 \implies f^* \le 0$, meaning **do not trade**).

## 13. How AI Should Interpret It
- Recommend **Fractional Kelly** (0.25×–0.5×) or **Fixed Fractional** capped by `RiskSettings.max_risk_per_trade_pct`.
- Explicitly reject any Martingale or "averaging down without a hard stop" sizing logic.

## 14. Related Concepts
- [17. Risk Management](17_risk_management.md)
- [20. Quantitative Analysis](20_quantitative_analysis.md)
- [22. Performance Evaluation](22_performance_evaluation.md)

## 15. Research Sources
- CFA Institute — Kelly Criterion, Volatility Drag & Geometric Compounding: https://www.cfainstitute.org/
- QuantStart / Quantitative Finance Literature — Money Management & Optimal Leverage: https://www.quantstart.com/articles/Money-Management-via-the-Kelly-Criterion/
