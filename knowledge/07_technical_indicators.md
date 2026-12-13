# 07. Technical Indicators

## 1. Introduction
Technical indicators apply mathematical transformations to historical price (OHLC) and volume data to quantify trend, momentum, volatility, and volume participation. Indicators do not predict the future; they summarize past data to help standardize decisions.

## 2. Complete Concept Explanation
Indicators fall into four primary categories:
1. **Trend**: Simple Moving Average (SMA), Exponential Moving Average (EMA), ADX.
2. **Momentum / Oscillators**: Relative Strength Index (RSI), Moving Average Convergence Divergence (MACD), Stochastic Oscillator.
3. **Volatility**: Average True Range (ATR), Bollinger Bands, Keltner Channels.
4. **Volume**: Volume-Weighted Average Price (VWAP), On-Balance Volume (OBV).

## 3. How the Concept Works
- **Lag vs. Noise Trade-Off**: Shorter lookback periods react faster to price changes but generate more false signals (whipsaws); longer periods smooth noise but lag turning points.
- **Confluence**: Combining non-redundant indicators (e.g., one trend filter + one volatility measure + one momentum gauge) avoids multicollinearity (using three momentum oscillators that all measure the same thing).

## 4. Mathematical Formulas
- **Exponential Moving Average (EMA)**:
  $$\text{EMA}_t = P_t \cdot \alpha + \text{EMA}_{t-1} \cdot (1 - \alpha), \quad \alpha = \frac{2}{n + 1}$$
- **Wilder's RSI ($n = 14$ default)**:
  $$\text{AvgGain}_t = \frac{\text{AvgGain}_{t-1} \cdot (n - 1) + \text{Gain}_t}{n}, \quad \text{AvgLoss}_t = \frac{\text{AvgLoss}_{t-1} \cdot (n - 1) + \text{Loss}_t}{n}$$
  $$\text{RS}_t = \frac{\text{AvgGain}_t}{\text{AvgLoss}_t}, \quad \text{RSI}_t = 100 - \frac{100}{1 + \text{RS}_t}$$
- **MACD $(12, 26, 9)$**:
  $$\text{MACD} = \text{EMA}_{12}(P) - \text{EMA}_{26}(P), \quad \text{Signal} = \text{EMA}_9(\text{MACD}), \quad \text{Hist} = \text{MACD} - \text{Signal}$$
- **Average True Range (ATR, $n = 14$)**:
  $$\text{TR}_t = \max\left(H_t - L_t,\ |H_t - C_{t-1}|,\ |L_t - C_{t-1}|\right), \quad \text{ATR}_t = \frac{\text{ATR}_{t-1}(n-1) + \text{TR}_t}{n}$$
- **Bollinger Bands $(20, 2)$**:
  $$\text{Middle} = \text{SMA}_{20}(C), \quad \text{Upper/Lower} = \text{Middle} \pm 2 \cdot \sigma_{20}(C)$$
- **Session VWAP**:
  $$\text{VWAP}_t = \frac{\sum_{i=1}^{t} \left(\frac{H_i + L_i + C_i}{3}\right) \cdot V_i}{\sum_{i=1}^{t} V_i}$$

## 5. Realistic Examples
- **ATR Volatility Sizing**: `NVDA` has a 14-day ATR of \$4.50. Setting a 1.5× ATR stop-loss places the stop \$6.75 away, adapting automatically when earnings-season volatility expands.
- **RSI Regime Behavior**: In a strong uptrend, RSI often oscillates between 40 and 85 rather than 30 and 70; shorting simply because RSI > 70 causes repeated losses against trend momentum.

## 6. Practical Applications
- Using **ATR** for stop-loss buffering and position sizing.
- Using **VWAP** as an intraday fair-value benchmark for institutional execution and mean-reversion/trend filters.
- Using **Bollinger Band width** to detect volatility compression ("squeezes") prior to expansion.

## 7. Entry and Exit Considerations
- Use trend indicators (e.g., 50/200 EMA slope) as regime filters, and momentum/pullback triggers for timing entries.
- Exit or tighten stops when volatility expands abnormally or momentum diverges against price at higher-timeframe resistance.

## 8. Advantages
- Objective, reproducible, and directly programmable in Layer 2 (`src/trademind/intelligence/indicators/`).

## 9. Disadvantages
- Backward-looking by construction; all price-based indicators lag sudden structural shifts.

## 10. Common Mistakes
- Over-optimizing indicator parameters on historical data (e.g., tuning RSI to 11.3 and MACD to 13/29/7) — a classic path to overfitting.
- Treating "overbought" (RSI > 70) as an automatic sell signal during strong trends.

## 11. Limitations
- Calculation conventions differ across platforms (e.g., Wilder smoothing vs. EMA in RSI, sample vs. population standard deviation in Bollinger Bands, session reset time in VWAP).

## 12. When Not to Use It
- Avoid trend-following moving average crossovers in tight, sideways ranges; avoid oscillators as reversal triggers in runaway trends.

## 13. How AI Should Interpret It
- Document exact parameter values and smoothing conventions whenever computing or citing an indicator.
- Pair indicators with market regime classification (`MarketRegime`) so trend indicators are not applied blindly in ranging markets.

## 14. Related Concepts
- [06. Price Action](06_price_action.md)
- [10. Volume and Order Flow](10_volume_and_order_flow.md)
- [20. Quantitative Analysis](20_quantitative_analysis.md)
- [21. Backtesting](21_backtesting.md)

## 15. Research Sources
- StockCharts ChartSchool — Technical Indicators & Overlays (RSI, MACD, ATR, Bollinger Bands, VWAP): https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays
- TradingView — Pine Script / Built-in Indicator Reference (VWAP & Wilder Smoothing): https://www.tradingview.com/support/solutions/43000502018-volume-weighted-average-price-vwap/
- CME Group — Technical Indicators Course: https://www.cmegroup.com/education/courses/technical-analysis.html
