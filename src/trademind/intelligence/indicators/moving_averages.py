"""Moving average, Bollinger Bands, and VWAP indicator calculations."""

from __future__ import annotations

import math

from trademind.core.exceptions import IndicatorCalculationError
from trademind.core.models import OHLCVBar


def _validate_period(period: int, *, name: str) -> None:
    if period < 1:
        raise IndicatorCalculationError(
            f"{name} period must be >= 1.",
            context={"indicator": name, "period": period},
        )


def sma(values: list[float], period: int) -> list[float | None]:
    """Simple Moving Average; returns None until `period` values are available."""
    _validate_period(period, name="SMA")
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    window_sum = sum(values[:period])
    out[period - 1] = window_sum / period
    for i in range(period, len(values)):
        window_sum += values[i] - values[i - period]
        out[i] = window_sum / period
    return out


def ema(values: list[float], period: int) -> list[float | None]:
    """Exponential Moving Average seeded with initial SMA, multiplier 2/(n+1)."""
    _validate_period(period, name="EMA")
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1.0)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * alpha + prev * (1.0 - alpha)
        out[i] = prev
    return out


def bollinger_bands(
    values: list[float],
    period: int = 20,
    std_dev_mult: float = 2.0,
) -> dict[str, list[float | None]]:
    """Bollinger Bands using SMA and population standard deviation (ddof=0)."""
    _validate_period(period, name="BollingerBands")
    if std_dev_mult <= 0:
        raise IndicatorCalculationError(
            "Bollinger Bands multiplier must be > 0.",
            context={"std_dev_mult": std_dev_mult},
        )
    middle = sma(values, period)
    upper: list[float | None] = [None] * len(values)
    lower: list[float | None] = [None] * len(values)
    bandwidth: list[float | None] = [None] * len(values)

    for i in range(period - 1, len(values)):
        mid = middle[i]
        assert mid is not None
        window = values[i - period + 1 : i + 1]
        variance = sum((x - mid) ** 2 for x in window) / period
        sd = math.sqrt(variance)
        up = mid + std_dev_mult * sd
        lo = mid - std_dev_mult * sd
        upper[i] = up
        lower[i] = lo
        bandwidth[i] = (up - lo) / mid if mid != 0 else 0.0

    return {"upper": upper, "middle": middle, "lower": lower, "bandwidth": bandwidth}


def vwap(bars: list[OHLCVBar], *, reset_daily: bool = True) -> list[float | None]:
    """Volume-Weighted Average Price using typical price (H+L+C)/3."""
    if not bars:
        return []
    out: list[float | None] = [None] * len(bars)
    cum_pv = 0.0
    cum_vol = 0.0
    prev_date = bars[0].timestamp.date()

    for i, bar in enumerate(bars):
        if reset_daily and bar.timestamp.date() != prev_date:
            cum_pv = 0.0
            cum_vol = 0.0
            prev_date = bar.timestamp.date()
        typical_price = (bar.high + bar.low + bar.close) / 3.0
        cum_pv += typical_price * bar.volume
        cum_vol += bar.volume
        out[i] = (cum_pv / cum_vol) if cum_vol > 0 else None
    return out
