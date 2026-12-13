"""Momentum and oscillator indicator calculations (RSI, MACD, Stoch, MFI, CCI, ROC)."""

from __future__ import annotations

from trademind.core.exceptions import IndicatorCalculationError
from trademind.core.models import OHLCVBar
from trademind.intelligence.indicators.moving_averages import ema, sma


def rsi(closes: list[float], period: int = 14) -> list[float | None]:
    """Wilder's smoothed Relative Strength Index (0 to 100)."""
    if period < 1:
        raise IndicatorCalculationError("RSI period must be >= 1.", context={"period": period})
    n = len(closes)
    out: list[float | None] = [None] * n
    if n <= period:
        return out

    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, n):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    out[period] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            out[i + 1] = 100.0
        else:
            rs = avg_gain / avg_loss
            out[i + 1] = 100.0 - (100.0 / (1.0 + rs))
    return out


def macd(
    closes: list[float],
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
) -> dict[str, list[float | None]]:
    """Moving Average Convergence Divergence (MACD line, signal line, histogram)."""
    if fast_period >= slow_period:
        raise IndicatorCalculationError(
            "MACD fast_period must be < slow_period.",
            context={"fast": fast_period, "slow": slow_period},
        )
    fast_ema = ema(closes, fast_period)
    slow_ema = ema(closes, slow_period)
    n = len(closes)
    macd_line: list[float | None] = [None] * n
    valid_macd_values: list[float] = []
    valid_indices: list[int] = []

    for i in range(n):
        f_val, s_val = fast_ema[i], slow_ema[i]
        if f_val is not None and s_val is not None:
            val = f_val - s_val
            macd_line[i] = val
            valid_macd_values.append(val)
            valid_indices.append(i)

    signal_compact = ema(valid_macd_values, signal_period)
    signal_line: list[float | None] = [None] * n
    histogram: list[float | None] = [None] * n

    for idx, sig_val in zip(valid_indices, signal_compact, strict=True):
        if sig_val is not None:
            m_val = macd_line[idx]
            assert m_val is not None
            signal_line[idx] = sig_val
            histogram[idx] = m_val - sig_val

    return {"macd": macd_line, "signal": signal_line, "histogram": histogram}


def stochastic(
    bars: list[OHLCVBar],
    k_period: int = 14,
    d_period: int = 3,
) -> dict[str, list[float | None]]:
    """Fast Stochastic %K and %D (SMA of %K)."""
    if k_period < 1 or d_period < 1:
        raise IndicatorCalculationError("Stochastic periods must be >= 1.")
    n = len(bars)
    k_vals: list[float | None] = [None] * n
    valid_k: list[float] = []
    valid_idx: list[int] = []

    for i in range(k_period - 1, n):
        window = bars[i - k_period + 1 : i + 1]
        highest = max(b.high for b in window)
        lowest = min(b.low for b in window)
        k = 50.0 if highest == lowest else ((bars[i].close - lowest) / (highest - lowest)) * 100.0
        k_vals[i] = k
        valid_k.append(k)
        valid_idx.append(i)

    d_compact = sma(valid_k, d_period)
    d_vals: list[float | None] = [None] * n
    for idx, d_val in zip(valid_idx, d_compact, strict=True):
        d_vals[idx] = d_val

    return {"k": k_vals, "d": d_vals}


def mfi(bars: list[OHLCVBar], period: int = 14) -> list[float | None]:
    """Money Flow Index (volume-weighted RSI from 0 to 100)."""
    if period < 1:
        raise IndicatorCalculationError("MFI period must be >= 1.")
    n = len(bars)
    out: list[float | None] = [None] * n
    if n <= period:
        return out

    typical = [(b.high + b.low + b.close) / 3.0 for b in bars]
    pos_mf = [0.0] * n
    neg_mf = [0.0] * n
    for i in range(1, n):
        raw_mf = typical[i] * bars[i].volume
        if typical[i] > typical[i - 1]:
            pos_mf[i] = raw_mf
        elif typical[i] < typical[i - 1]:
            neg_mf[i] = raw_mf

    for i in range(period, n):
        pos_sum = sum(pos_mf[i - period + 1 : i + 1])
        neg_sum = sum(neg_mf[i - period + 1 : i + 1])
        if neg_sum == 0 and pos_sum == 0:
            out[i] = 50.0
        elif neg_sum == 0:
            out[i] = 100.0
        else:
            ratio = pos_sum / neg_sum
            out[i] = 100.0 - (100.0 / (1.0 + ratio))
    return out


def cci(bars: list[OHLCVBar], period: int = 20) -> list[float | None]:
    """Commodity Channel Index using Lambert's 0.015 constant."""
    if period < 1:
        raise IndicatorCalculationError("CCI period must be >= 1.")
    n = len(bars)
    out: list[float | None] = [None] * n
    if n < period:
        return out

    typical = [(b.high + b.low + b.close) / 3.0 for b in bars]
    tp_sma = sma(typical, period)
    for i in range(period - 1, n):
        mean_tp = tp_sma[i]
        assert mean_tp is not None
        window = typical[i - period + 1 : i + 1]
        mean_dev = sum(abs(x - mean_tp) for x in window) / period
        out[i] = 0.0 if mean_dev == 0 else (typical[i] - mean_tp) / (0.015 * mean_dev)
    return out


def roc(closes: list[float], period: int = 12) -> list[float | None]:
    """Rate of Change percentage over `period` bars."""
    if period < 1:
        raise IndicatorCalculationError("ROC period must be >= 1.")
    out: list[float | None] = [None] * len(closes)
    for i in range(period, len(closes)):
        prev = closes[i - period]
        out[i] = ((closes[i] - prev) / prev) * 100.0 if prev != 0 else 0.0
    return out
