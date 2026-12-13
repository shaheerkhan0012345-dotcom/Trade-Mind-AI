# 24. Portfolio Management and Monitoring

## 1. Introduction
Portfolio management and monitoring oversee the *aggregate* book of positions, cash reserves, correlations, sector/currency exposures, and real-time PnL—ensuring that individually valid trades do not combine into an unintended concentrated bet.

## 2. Complete Concept Explanation
Core portfolio-level responsibilities (mapped to Layer 3 `TradeMonitor`):
- **Aggregate Exposure & Netting**: Tracking gross exposure ($\sum |\text{Long}| + \sum |\text{Short}|$) and net exposure ($\sum \text{Long} - \sum \text{Short}$).
- **Correlation Clustering**: Five separate long trades in `NVDA`, `AMD`, `SMH`, `QQQ`, and `BTC` may look diversified by ticker count, yet behave as a single high-beta tech/liquidity bet during a selloff.
- **Real-Time PnL & Margin Monitoring**: Tracking unrealized PnL, realized daily PnL, available margin/buying power, and proximity to `max_daily_loss_pct` or `max_open_positions`.
- **Health Checks & Reconciliation**: Verifying local position state matches broker/exchange API state and detecting stale data feeds.

## 3. How the Concept Works
1. Before approving a new `OrderRequest`, evaluate current open `Position` objects.
2. Check position count (`max_open_positions`), daily realized + unrealized loss (`max_daily_loss_pct`), and sector/currency concentration.
3. Continuously mark open positions to market (`current_price`), compute `unrealized_pnl`, and trigger alerts or protective exits if portfolio thresholds are breached.

## 4. Mathematical Formulas
- **Portfolio Variance (Two-Asset Example)**:
  $$\sigma_p^2 = w_1^2 \sigma_1^2 + w_2^2 \sigma_2^2 + 2 w_1 w_2 \rho_{1,2} \sigma_1 \sigma_2$$
  When $\rho_{1,2} \to +1$, diversification disappears and portfolio risk equals the weighted sum of individual risks.
- **Gross vs. Net Leverage**:
  $$\text{Gross Leverage} = \frac{\sum |V_i|}{E}, \quad \text{Net Exposure} = \frac{\sum V_i}{E}$$
  Where $V_i$ is signed position notional value and $E$ is account equity.

## 5. Realistic Examples
- **Hidden Correlation Risk**: A trader has 1% risk on `EUR/USD` long, 1% risk on `GBP/USD` long, and 1% risk on `AUD/USD` long. When US CPI prints hot and `DXY` spikes, all three stop out simultaneously for a -3% portfolio loss in minutes.

## 6. Practical Applications
- Implementing `TradeMonitor.list_open_positions()` and `TradeMonitor.check_health()` in `src/trademind/execution/monitoring/`.
- Enforcing portfolio-level heat limits (e.g., max 4%–5% total open risk across all active positions).

## 7. Entry and Exit Considerations
- Reject or downsize new entries that share >0.70 correlation with an already-open position unless total combined risk remains within cap.
- Reconcile broker positions and open orders at startup and on a regular heartbeat.

## 8. Advantages
- Prevents "death by correlated stop-outs" and silent margin creep.
- Keeps operational state synchronized between local Layer 3 tracking and external brokers.

## 9. Disadvantages
- Requires accurate real-time price feeds across all held instruments and consistent currency conversion to base equity.

## 10. Common Mistakes
- Counting number of tickers as diversification without checking underlying factor/macro correlation.
- Failing to reconcile local state after a network disconnect or partial fill.

## 11. Limitations
- Historical correlation matrices underestimate tail co-movement during systemic market panics.

## 12. When Not to Use It
- Portfolio monitoring should **never** be disabled while positions are open or live/paper execution is active.

## 13. How AI Should Interpret It
- Always evaluate a new trade proposal in the context of existing open positions and aggregate daily PnL, not in isolation.

## 14. Related Concepts
- [17. Risk Management](17_risk_management.md)
- [19. Trade Execution](19_trade_execution.md)
- [22. Performance Evaluation](22_performance_evaluation.md)

## 15. Research Sources
- CFA Institute — Portfolio Risk, Diversification & Correlation: https://www.cfainstitute.org/
- SEC Investor.gov — Diversification & Asset Allocation Basics: https://www.investor.gov/introduction-investing/getting-started/asset-allocation
