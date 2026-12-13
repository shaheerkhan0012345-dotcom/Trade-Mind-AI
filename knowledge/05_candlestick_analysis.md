# 05. Candlestick Analysis

## 1. Introduction
Japanese candlestick charting visualizes open, high, low, and close (OHLC) prices within a fixed time or volume interval, encoding buyer-seller control, rejection, and momentum shifts in a single bar or multi-bar sequence.

## 2. Complete Concept Explanation
A candlestick consists of:
- **Real Body**: Distance between Open and Close (bullish when $\text{Close} > \text{Open}$; bearish when $\text{Close} < \text{Open}$).
- **Upper Shadow (Wick)**: Distance from the top of the real body to the High (represents rejected higher prices).
- **Lower Shadow (Wick)**: Distance from the bottom of the real body to the Low (represents rejected lower prices).

Key pattern families:
- **Single-Candle Patterns**: Marubozu (strong conviction), Doji (indecision), Hammer / Shooting Star (pin-bar rejections).
- **Multi-Candle Patterns**: Bullish/Bearish Engulfing, Morning/Evening Star, Inside Bar (compression).

## 3. How the Concept Works
Candlesticks summarize auction dynamics inside a bar:
1. A long lower wick at a prior support level indicates aggressive buying absorbed selling pressure before the bar closed.
2. A large full-bodied candle closing near its high/low signals directional imbalance.
3. Context determines meaning: a Hammer after a prolonged downtrend at support carries far more weight than an identical candle in the middle of a choppy range.

## 4. Mathematical Formulas
- **Body Size & Total Range**:
  $$\text{Body} = |\text{Close} - \text{Open}|, \quad \text{Range} = \text{High} - \text{Low}$$
- **Upper & Lower Wick Ratios**:
  $$\text{Upper Wick} = \text{High} - \max(\text{Open}, \text{Close}), \quad \text{Lower Wick} = \min(\text{Open}, \text{Close}) - \text{Low}$$
  $$\text{Body Ratio} = \frac{\text{Body}}{\text{Range}} \quad (\text{for } \text{Range} > 0)$$
- **Quantitative Pin-Bar Filter (Example)**:
  $$\text{Lower Wick} \ge 2 \times \text{Body} \quad \text{and} \quad \text{Upper Wick} \le 0.2 \times \text{Range}$$

## 5. Realistic Examples
- **Bullish Engulfing at Support**: `EUR/USD` 4H pulls back to `1.0800` support, prints a small red candle (`1.0808` to `1.0802`), followed by a large green candle opening at `1.0801` and closing at `1.0835`. The engulfing candle confirms buyers absorbed supply at support.
- **False Pin Bar in Chop**: A Hammer forms mid-range on low volume during the quiet Asian session; price immediately drifts sideways and invalidates the low.

## 6. Practical Applications
- Using candle close confirmation at key structural levels rather than entering prematurely on unclosed wicks.
- Quantifying candle geometry (body-to-range and wick-to-body ratios) for rule-based screening.

## 7. Entry and Exit Considerations
- **Entry**: Enter after candle close confirms rejection/engulfing, or on a 50% retrace of a large confirmation candle to improve R:R.
- **Stop-Loss**: Place beyond the extreme wick of the signal candle (plus a small volatility buffer).

## 8. Advantages
- Intuitive visual summary of intrabar momentum and rejection.
- Universally applicable across timeframes and asset classes.

## 9. Disadvantages
- Low standalone predictive power; empirical studies show single-candle patterns without trend/level context perform near random.
- Sensitive to broker/exchange session close times (especially on 4H and Daily FX/crypto charts).

## 10. Common Mistakes
- Trading every Doji or Pin Bar regardless of market structure, trend, or volume.
- Acting on a candle pattern *before* the bar has closed.

## 11. Limitations
- Time-based candlesticks hide intrabar sequence (you cannot tell from OHLC alone whether the high or low occurred first).

## 12. When Not to Use It
- Avoid relying on candlestick patterns on ultra-low timeframes (`1m` in thin markets) or during news spikes where wicks reflect temporary liquidity gaps.

## 13. How AI Should Interpret It
- Evaluate candlestick patterns **only** as confirmation signals at pre-identified structural levels, never as standalone trade triggers.
- Always verify whether the bar is closed before treating OHLC geometry as final.

## 14. Related Concepts
- [06. Price Action](06_price_action.md)
- [08. Advanced Chart Analysis](08_advanced_chart_analysis.md)
- [16. Trading Setup Recognition](16_trading_setup_recognition.md)

## 15. Research Sources
- CME Group — Candlestick Charting Education: https://www.cmegroup.com/education/courses/technical-analysis/understanding-candlestick-charts.html
- StockCharts ChartSchool — Candlestick Patterns: https://chartschool.stockcharts.com/table-of-contents/chart-analysis/candlestick-patterns
