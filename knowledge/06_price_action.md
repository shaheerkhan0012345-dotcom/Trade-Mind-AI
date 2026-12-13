# 06. Price Action

## 1. Introduction
Price action is the discipline of analyzing raw price movement—swing highs, swing lows, trend structure, support/resistance, and break-retest behavior—without relying heavily on lagging derivative indicators.

## 2. Complete Concept Explanation
Price action organizes market behavior into structural states:
- **Uptrend**: Sequence of Higher Highs (HH) and Higher Lows (HL).
- **Downtrend**: Sequence of Lower Highs (LH) and Lower Lows (LL).
- **Range / Consolidation**: Price oscillating between horizontal support and resistance boundaries.
- **Break of Structure (BOS) / Trend Change**: When price closes decisively beyond a prior swing high/low, signaling trend continuation or reversal.

## 3. How the Concept Works
1. **Swing Identification**: Identify significant pivot highs and lows using an $N$-bar fractal or ATR-filtered zigzag.
2. **Level Mapping**: Mark horizontal zones where price previously reversed sharply or consolidated before an impulse move.
3. **Role Reversal (Polarity)**: Broken resistance frequently acts as new support, and broken support acts as new resistance, as trapped participants exit at breakeven and breakout traders add on retests.

## 4. Mathematical Formulas
- **$N$-Bar Swing High / Low Definition**:
  $$\text{Swing High}_t \iff \text{High}_t = \max(\text{High}_{t-k}, \dots, \text{High}_{t+k})$$
  $$\text{Swing Low}_t \iff \text{Low}_t = \min(\text{Low}_{t-k}, \dots, \text{Low}_{t+k})$$
- **Trend Impulse vs. Retracement Ratio**:
  $$\text{Retracement \%} = \frac{|P_{\text{retrace}} - P_{\text{extreme}}|}{|\text{Impulse Range}|}$$

## 5. Realistic Examples
- **Break-and-Retest in `SPY`**: `SPY` consolidates below \$540 resistance for three sessions, breaks above on strong volume to \$545, then pulls back to \$540.20 where buyers defend the prior ceiling, offering a defined-risk long entry with a stop below \$538.50.

## 6. Practical Applications
- Determining directional bias across multiple timeframes (e.g., Daily structure for bias, 1H/15m structure for execution).
- Placing structural stop-losses at invalidation points (the swing low/high that, if broken, disproves the trend thesis).

## 7. Entry and Exit Considerations
- **Pullback Entries**: Enter near higher lows in uptrends or lower highs in downtrends rather than chasing extended impulses.
- **Structural Exits**: Trail stops behind newly formed higher lows (longs) or lower highs (shorts), or take profits at opposing higher-timeframe supply/demand zones.

## 8. Advantages
- Zero indicator lag; reflects actual executed market prices.
- Provides natural, objective invalidation levels for stop-loss placement.

## 9. Disadvantages
- Subjectivity in choosing which swing highs/lows are "significant" when discretionary rules are not formalized.

## 10. Common Mistakes
- Drawing dozens of minor lines across a chart until every price tick hits a "level."
- Fighting a higher-timeframe impulse trend based on a minor lower-timeframe counter-trend break.

## 11. Limitations
- Pure price action ignores underlying volume, order flow absorption, and upcoming macroeconomic catalysts unless paired with other modules.

## 12. When Not to Use It
- Avoid relying on clean break-and-retest geometry during erratic, news-driven whipsaw regimes or illiquid pre-market sessions.

## 13. How AI Should Interpret It
- Formalize swing detection algorithmically (e.g., $k$-bar pivots or ATR thresholds) to eliminate subjective bias.
- Always pair price action bias with volatility (ATR) and macro event checks before emitting a signal.

## 14. Related Concepts
- [05. Candlestick Analysis](05_candlestick_analysis.md)
- [08. Advanced Chart Analysis](08_advanced_chart_analysis.md)
- [09. Smart Money Concepts](09_smart_money_concepts.md)
- [16. Trading Setup Recognition](16_trading_setup_recognition.md)

## 15. Research Sources
- CME Group — Technical Analysis: Support, Resistance & Trends: https://www.cmegroup.com/education/courses/technical-analysis.html
- StockCharts ChartSchool — Dow Theory & Market Structure: https://chartschool.stockcharts.com/table-of-contents/market-analysis/dow-theory
