"""Trend, volatility, and volume indicators (ATR, ADX, Supertrend, Ichimoku, PSAR, OBV)."""

from __future__ import annotations

from trademind.core.exceptions import IndicatorCalculationError
from trademind.core.models import OHLCVBar


def _true_ranges(bars: list[OHLCVBar]) -> list[float]:
    if not bars:
        return []
    tr = [bars[0].high - bars[0].low]
    for i in range(1, len(bars)):
        prev_close = bars[i - 1].close
        tr.append(
            max(
                bars[i].high - bars[i].low,
                abs(bars[i].high - prev_close),
                abs(bars[i].low - prev_close),
            )
        )
    return tr


def atr(bars: list[OHLCVBar], period: int = 14) -> list[float | None]:
    """Wilder's Average True Range."""
    if period < 1:
        raise IndicatorCalculationError("ATR period must be >= 1.")
    n = len(bars)
    out: list[float | None] = [None] * n
    if n < period:
        return out
    tr = _true_ranges(bars)
    prev_atr = sum(tr[:period]) / period
    out[period - 1] = prev_atr
    for i in range(period, n):
        prev_atr = (prev_atr * (period - 1) + tr[i]) / period
        out[i] = prev_atr
    return out


def adx(bars: list[OHLCVBar], period: int = 14) -> dict[str, list[float | None]]:
    """Wilder's Average Directional Index (+DI, -DI, ADX)."""
    if period < 1:
        raise IndicatorCalculationError("ADX period must be >= 1.")
    n = len(bars)
    plus_di: list[float | None] = [None] * n
    minus_di: list[float | None] = [None] * n
    adx_vals: list[float | None] = [None] * n
    if n < 2 * period:
        return {"plus_di": plus_di, "minus_di": minus_di, "adx": adx_vals}

    tr = _true_ranges(bars)
    plus_dm = [0.0] * n
    minus_dm = [0.0] * n
    for i in range(1, n):
        up_move = bars[i].high - bars[i - 1].high
        down_move = bars[i - 1].low - bars[i].low
        if up_move > down_move and up_move > 0:
            plus_dm[i] = up_move
        if down_move > up_move and down_move > 0:
            minus_dm[i] = down_move

    sm_tr = sum(tr[1 : period + 1])
    sm_plus = sum(plus_dm[1 : period + 1])
    sm_minus = sum(minus_dm[1 : period + 1])

    dx_list: list[float] = []
    for i in range(period, n):
        if i > period:
            sm_tr = sm_tr - (sm_tr / period) + tr[i]
            sm_plus = sm_plus - (sm_plus / period) + plus_dm[i]
            sm_minus = sm_minus - (sm_minus / period) + minus_dm[i]
        p_di = (100.0 * sm_plus / sm_tr) if sm_tr > 0 else 0.0
        m_di = (100.0 * sm_minus / sm_tr) if sm_tr > 0 else 0.0
        plus_di[i] = p_di
        minus_di[i] = m_di
        denom = p_di + m_di
        dx = (100.0 * abs(p_di - m_di) / denom) if denom > 0 else 0.0
        dx_list.append(dx)
        if len(dx_list) == period:
            adx_vals[i] = sum(dx_list) / period
        elif len(dx_list) > period:
            prev_adx = adx_vals[i - 1]
            assert prev_adx is not None
            adx_vals[i] = (prev_adx * (period - 1) + dx) / period

    return {"plus_di": plus_di, "minus_di": minus_di, "adx": adx_vals}


def supertrend(
    bars: list[OHLCVBar],
    period: int = 10,
    multiplier: float = 3.0,
) -> dict[str, list[float | int | None]]:
    """ATR-based Supertrend band and direction (1 = bullish, -1 = bearish)."""
    atr_vals = atr(bars, period)
    n = len(bars)
    line: list[float | int | None] = [None] * n
    direction: list[float | int | None] = [None] * n
    if n < period:
        return {"supertrend": line, "direction": direction}

    final_upper = [0.0] * n
    final_lower = [0.0] * n
    dir_state = [1] * n

    for i in range(period - 1, n):
        cur_atr = atr_vals[i]
        assert cur_atr is not None
        hl2 = (bars[i].high + bars[i].low) / 2.0
        basic_upper = hl2 + multiplier * cur_atr
        basic_lower = hl2 - multiplier * cur_atr

        if i == period - 1:
            final_upper[i] = basic_upper
            final_lower[i] = basic_lower
            dir_state[i] = 1 if bars[i].close >= basic_lower else -1
        else:
            prev_upper = final_upper[i - 1]
            prev_lower = final_lower[i - 1]
            prev_close = bars[i - 1].close
            final_upper[i] = (
                basic_upper if (basic_upper < prev_upper or prev_close > prev_upper) else prev_upper
            )
            final_lower[i] = (
                basic_lower if (basic_lower > prev_lower or prev_close < prev_lower) else prev_lower
            )

            if dir_state[i - 1] == 1:
                dir_state[i] = -1 if bars[i].close < final_lower[i] else 1
            else:
                dir_state[i] = 1 if bars[i].close > final_upper[i] else -1

        direction[i] = dir_state[i]
        line[i] = final_lower[i] if dir_state[i] == 1 else final_upper[i]

    return {"supertrend": line, "direction": direction}


def ichimoku(
    bars: list[OHLCVBar],
    tenkan_period: int = 9,
    kijun_period: int = 26,
    senkou_b_period: int = 52,
) -> dict[str, list[float | None]]:
    """Ichimoku Kinko Hyo components (Tenkan, Kijun, Senkou A/B, Chikou)."""
    n = len(bars)

    def _midpoint(idx: int, period: int) -> float | None:
        if idx < period - 1:
            return None
        w = bars[idx - period + 1 : idx + 1]
        return (max(b.high for b in w) + min(b.low for b in w)) / 2.0

    tenkan = [_midpoint(i, tenkan_period) for i in range(n)]
    kijun = [_midpoint(i, kijun_period) for i in range(n)]
    senkou_a: list[float | None] = [None] * n
    senkou_b: list[float | None] = [None] * n
    chikou: list[float | None] = [None] * n

    for i in range(n):
        t_val, k_val = tenkan[i], kijun[i]
        if t_val is not None and k_val is not None:
            senkou_a[i] = (t_val + k_val) / 2.0
        senkou_b[i] = _midpoint(i, senkou_b_period)
        if i + kijun_period < n:
            chikou[i] = bars[i + kijun_period].close

    return {
        "tenkan": tenkan,
        "kijun": kijun,
        "senkou_a": senkou_a,
        "senkou_b": senkou_b,
        "chikou": chikou,
    }


def parabolic_sar(
    bars: list[OHLCVBar],
    af_start: float = 0.02,
    af_step: float = 0.02,
    af_max: float = 0.20,
) -> dict[str, list[float | int | None]]:
    """Wilder's Parabolic SAR and trend direction (1 = up, -1 = down)."""
    n = len(bars)
    sar_vals: list[float | int | None] = [None] * n
    dir_vals: list[float | int | None] = [None] * n
    if n < 2:
        return {"sar": sar_vals, "direction": dir_vals}

    uptrend = bars[1].close >= bars[0].close
    sar = bars[0].low if uptrend else bars[0].high
    ep = bars[1].high if uptrend else bars[1].low
    af = af_start

    sar_vals[0] = sar
    dir_vals[0] = 1 if uptrend else -1

    for i in range(1, n):
        prev_sar = sar
        sar = prev_sar + af * (ep - prev_sar)

        if uptrend:
            sar = min(sar, bars[i - 1].low)
            if i >= 2:
                sar = min(sar, bars[i - 2].low)
            if bars[i].low < sar:
                uptrend = False
                sar = ep
                ep = bars[i].low
                af = af_start
            else:
                if bars[i].high > ep:
                    ep = bars[i].high
                    af = min(af + af_step, af_max)
        else:
            sar = max(sar, bars[i - 1].high)
            if i >= 2:
                sar = max(sar, bars[i - 2].high)
            if bars[i].high > sar:
                uptrend = True
                sar = ep
                ep = bars[i].high
                af = af_start
            else:
                if bars[i].low < ep:
                    ep = bars[i].low
                    af = min(af + af_step, af_max)

        sar_vals[i] = sar
        dir_vals[i] = 1 if uptrend else -1

    return {"sar": sar_vals, "direction": dir_vals}


def obv(bars: list[OHLCVBar]) -> list[float]:
    """On-Balance Volume."""
    if not bars:
        return []
    out = [0.0] * len(bars)
    for i in range(1, len(bars)):
        if bars[i].close > bars[i - 1].close:
            out[i] = out[i - 1] + bars[i].volume
        elif bars[i].close < bars[i - 1].close:
            out[i] = out[i - 1] - bars[i].volume
        else:
            out[i] = out[i - 1]
    return out
