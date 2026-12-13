# 23. Trading Psychology

## 1. Introduction
Trading psychology examines the cognitive biases and emotional responses—fear, greed, loss aversion, overconfidence, and revenge trading—that cause human traders to override well-tested rules. Even systematic traders suffer from psychological failure when they manually intervene or abandon models during normal drawdowns.

## 2. Complete Concept Explanation
Key behavioral finance biases documented in academic research:
- **Loss Aversion & Prospect Theory (Kahneman & Tversky)**: Losses hurt roughly twice as much psychologically as equivalent gains feel good, causing traders to cut winners too early and hold losers too long ("disposition effect").
- **Overconfidence & Recency Bias**: Scaling up recklessly after a 5-trade winning streak or assuming the most recent market regime will last forever.
- **Revenge Trading / Tilt**: Increasing size or taking impulsive low-quality setups immediately after a loss to "win it back."
- **FOMO (Fear of Missing Out)**: Chasing extended breakouts far from valid invalidation levels.

## 3. How the Concept Works
Emotional errors occur when uncertainty meets unhedged ego or oversized financial risk:
1. Over-sized positions trigger amygdala fight-or-flight responses on normal price noise.
2. Traders rationalize breaking rules ("I'll give the stop just a little more room").
3. Systematic pre-commitment (automated stop-losses, daily loss circuit breakers, checklists, and trade journaling) removes in-the-moment discretion.

## 4. Mathematical Formulas
- **Asymmetric Value Function (Prospect Theory Concept)**:
  $$v(x) = \begin{cases} x^{\alpha} & \text{if } x \ge 0 \\ -\lambda (-x)^{\beta} & \text{if } x < 0 \end{cases}$$
  Where empirical studies find $\lambda \approx 2.0\text{–}2.5$ (loss aversion coefficient), explaining why traders irrationally risk large losses to avoid realizing a small loss.

## 5. Realistic Examples
- **Disposition Effect**: A trader buys `MSFT` at \$420 with a target at \$440 and stop at \$410. When it hits \$426, fear of giving back \$6 causes an early exit. On the next trade, it drops to \$410, and the trader removes the stop hoping it will bounce back to breakeven—turning a 1R loss into a 4R loss.

## 6. Practical Applications
- Enforcing automated Layer 3 daily loss limits (`max_daily_loss_pct`) that lock out new orders after hitting the cap.
- Maintaining a structured trade journal tagging rule adherence vs. emotional overrides.

## 7. Entry and Exit Considerations
- Pre-define entry, stop-loss, and target *before* clicking buy/sell; treat post-entry modifications as valid only for trailing stops in the direction of profit.
- Step away from execution after hitting a daily loss limit or experiencing emotional tilt.

## 8. Advantages
- Recognizing behavioral traps preserves discipline and allows positive-expectancy strategies to play out over large sample sizes.

## 9. Disadvantages
- Self-awareness alone rarely prevents tilt under stress; mechanical guardrails (pre-trade risk gates and hard stops) are still required.

## 10. Common Mistakes
- Diagnosing a behavioral execution problem (breaking rules) as a strategy problem and constantly switching strategies.
- Trading with money needed for essential living expenses, which amplifies fear and loss aversion.

## 11. Limitations
- Psychological discipline cannot fix a strategy that has negative mathematical expectancy.

## 12. When Not to Use It
- Never rely on willpower alone when fatigued, ill, or emotionally compromised—use automated circuit breakers or stay flat.

## 13. How AI Should Interpret It
- Act as an objective, unemotional risk officer: remind users of pre-defined invalidation rules, R:R minimums, and daily loss caps without encouraging FOMO or revenge sizing.

## 14. Related Concepts
- [17. Risk Management](17_risk_management.md)
- [18. Money Management](18_money_management.md)
- [22. Performance Evaluation](22_performance_evaluation.md)

## 15. Research Sources
- Nobel Prize / Kahneman & Tversky — Prospect Theory & Behavioral Economics: https://www.nobelprize.org/prizes/economic-sciences/2002/kahneman/facts/
- FINRA Investor Education — Behavioral Biases in Investing: https://www.finra.org/investors/insights
