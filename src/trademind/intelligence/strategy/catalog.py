"""Formal catalog of trading strategies with explicit rules and limitations."""

from __future__ import annotations

from trademind.core.models import AssetClass, MarketRegime
from trademind.intelligence.strategy.schemas import StrategyDefinition

STRATEGY_CATALOG: dict[str, StrategyDefinition] = {
    "trend_following": StrategyDefinition(
        name="trend_following",
        category="Strong Trend",
        compatible_regimes=[MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN],
        entry_conditions=[
            "Price structure confirms HH/HL (uptrend) or LH/LL (downtrend).",
            "Trend indicator (Supertrend / EMA alignment) agrees with structural bias.",
        ],
        confirmation_rules=[
            "ADX(14) >= 20 indicating directional trend strength.",
            "Higher timeframe bias does not contradict lower timeframe direction.",
        ],
        exit_conditions=[
            "Trailing stop behind swing low/high or Supertrend flip.",
            "Target opposing higher-timeframe structural level.",
        ],
        stop_loss_methodology="Structural swing invalidation or 1.5x-2.0x ATR(14) buffer.",
        risk_constraints=[
            "Minimum R:R >= 1.5.",
            "No Tier-1 macro event blackout within holding window.",
        ],
        known_limitations=[
            "Underperforms and suffers whipsaws during sideways range transitions.",
            "Lower win rate (35%-45%) requiring strict loss cutting.",
        ],
    ),
    "pullback_trading": StrategyDefinition(
        name="pullback_trading",
        category="Strong Trend",
        compatible_regimes=[MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN],
        entry_conditions=[
            "Established HTF/LTF trend with temporary retracement toward support, EMA, or VWAP.",
            "Retest or FVG/discount-premium alignment without breaking trend invalidation.",
        ],
        confirmation_rules=[
            "Rejection candlestick or momentum stabilization near pullback zone.",
            "RSI remains in trend-supportive zone (not deeply broken against trend).",
        ],
        exit_conditions=[
            "Scale/exit at prior swing extreme or 2R+ structural extension.",
        ],
        stop_loss_methodology="Beyond the pullback swing extreme or 1.25x ATR(14).",
        risk_constraints=[
            "Avoid entering if pullback breaks major trend structure (CHoCH).",
        ],
        known_limitations=[
            "Shallow pullbacks may miss entry; deep pullbacks can turn into full reversals.",
        ],
    ),
    "momentum_continuation": StrategyDefinition(
        name="momentum_continuation",
        category="Strong Trend",
        compatible_regimes=[MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN],
        entry_conditions=[
            "Confirmed breakout/breakdown beyond prior swing level.",
            "MACD histogram and ROC(12) aligned with breakout direction.",
        ],
        confirmation_rules=[
            "Above-average volume (relative volume >= 1.2x) confirming participation.",
            "Closed bar beyond level (no unclosed wick chasing).",
        ],
        exit_conditions=[
            "Measured move target or momentum divergence at resistance/support.",
        ],
        stop_loss_methodology="Inside broken structure or 1.5x ATR(14) from entry.",
        risk_constraints=[
            "Reject if price is already severely overextended from VWAP/EMA.",
        ],
        known_limitations=[
            "Vulnerable to false breakouts in thin liquidity.",
        ],
        supported_markets=[AssetClass.CRYPTO, AssetClass.EQUITY, AssetClass.COMMODITY],
        requires_reliable_volume=True,
    ),
    "range_trading": StrategyDefinition(
        name="range_trading",
        category="Sideways Market",
        compatible_regimes=[MarketRegime.RANGING, MarketRegime.LOW_VOLATILITY],
        entry_conditions=[
            "Clear horizontal support and resistance boundaries with ADX(14) < 25.",
            "Price near range boundary (support for long, resistance for short).",
        ],
        confirmation_rules=[
            "Rejection candle or oscillator extreme (RSI < 35 at support / > 65 at resistance).",
        ],
        exit_conditions=[
            "Mid-range equilibrium or opposite range boundary.",
        ],
        stop_loss_methodology="Tight invalidation outside range boundary (0.5x-1.0x ATR).",
        risk_constraints=[
            "Must respect R:R >= 1.5; reject mid-range entries.",
        ],
        known_limitations=[
            "Suffers immediate stop-out when the range eventually breaks out.",
        ],
    ),
    "mean_reversion": StrategyDefinition(
        name="mean_reversion",
        category="Sideways Market",
        compatible_regimes=[MarketRegime.RANGING, MarketRegime.LOW_VOLATILITY],
        entry_conditions=[
            "Price stretched toward Bollinger Band outer envelope or >1.5x ATR from VWAP/SMA.",
            "Non-trending regime (ADX < 25) without fundamental breakout catalyst.",
        ],
        confirmation_rules=[
            "Stochastic/RSI extreme turning back toward neutral.",
        ],
        exit_conditions=[
            "Return to 20-SMA, Bollinger middle band, or session VWAP.",
        ],
        stop_loss_methodology="Fixed 1.25x ATR(14) beyond extreme.",
        risk_constraints=[
            "Never fade strong trending breakouts or high-impact news impulses.",
        ],
        known_limitations=[
            "Negative skew: rare trend breakouts can cause sharp losses if stops are omitted.",
        ],
    ),
    "volatility_breakout": StrategyDefinition(
        name="volatility_breakout",
        category="High Volatility / Compression Release",
        compatible_regimes=[
            MarketRegime.HIGH_VOLATILITY,
            MarketRegime.RANGING,
            MarketRegime.TRENDING_UP,
            MarketRegime.TRENDING_DOWN,
        ],
        entry_conditions=[
            "Prior volatility compression (consolidation or narrow BB width) then expansion.",
            "Volume spike confirming breakout direction.",
        ],
        confirmation_rules=[
            "Confirmed candle close outside consolidation range.",
        ],
        exit_conditions=[
            "Trailing ATR stop or 2.0x-3.0x ATR expansion target.",
        ],
        stop_loss_methodology=(
            "2.0x ATR(14) or opposite side of compression box, with reduced position size."
        ),
        risk_constraints=[
            "Reduce risk per trade by 50% in HIGH_VOLATILITY regimes.",
        ],
        known_limitations=[
            "Wide stops require smaller position sizes; high whipsaw risk on news spikes.",
        ],
        supported_markets=[AssetClass.CRYPTO, AssetClass.EQUITY, AssetClass.COMMODITY],
        requires_reliable_volume=True,
    ),
}
