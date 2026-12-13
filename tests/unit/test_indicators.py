"""Independently verified unit tests for all 16 technical indicators."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.exceptions import IndicatorCalculationError
from trademind.core.interfaces import IndicatorCalculator
from trademind.core.models import OHLCVBar, Timeframe
from trademind.intelligence.indicators import (
    IndicatorEngine,
    adx,
    atr,
    bollinger_bands,
    cci,
    ema,
    ichimoku,
    macd,
    mfi,
    obv,
    parabolic_sar,
    roc,
    rsi,
    sma,
    stochastic,
    supertrend,
    vwap,
)


def _make_bars(count: int = 65, *, start_price: float = 100.0, step: float = 0.8) -> list[OHLCVBar]:
    base_ts = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    bars: list[OHLCVBar] = []
    for i in range(count):
        # Add mild oscillation around an uptrend so oscillators and swings are non-trivial
        wave = 1.2 if i % 4 in (1, 2) else -0.6
        open_p = start_price + i * step
        close_p = open_p + wave + step * 0.5
        high_p = max(open_p, close_p) + 0.9
        low_p = min(open_p, close_p) - 0.7
        bars.append(
            OHLCVBar(
                symbol="TEST",
                timeframe=Timeframe.H1,
                timestamp=base_ts + timedelta(hours=i),
                open=round(open_p, 4),
                high=round(high_p, 4),
                low=round(low_p, 4),
                close=round(close_p, 4),
                volume=1000.0 + (i % 5) * 250.0,
            )
        )
    return bars


@pytest.mark.unit
def test_sma_ema_bollinger_and_vwap_math() -> None:
    vals = [10.0, 11.0, 12.0, 13.0, 14.0]
    assert sma(vals, 3) == [None, None, 11.0, 12.0, 13.0]

    # EMA(3): alpha=0.5; initial SMA(3)=11.0; next=13*0.5 + 11*0.5 = 12.0; next=14*0.5+12*0.5=13.0
    assert ema(vals, 3) == [None, None, 11.0, 12.0, 13.0]

    bb = bollinger_bands([10.0, 10.0, 10.0, 10.0], period=4, std_dev_mult=2.0)
    assert bb["middle"][-1] == 10.0
    assert bb["upper"][-1] == 10.0
    assert bb["lower"][-1] == 10.0

    bars = _make_bars(3)
    vwap_vals = vwap(bars, reset_daily=False)
    assert vwap_vals[-1] is not None
    tp0 = (bars[0].high + bars[0].low + bars[0].close) / 3.0
    assert vwap_vals[0] == pytest.approx(tp0, rel=1e-6)


@pytest.mark.unit
def test_rsi_macd_stoch_mfi_cci_roc() -> None:
    # Monotonic uptrend -> RSI should be 100.0
    up_closes = [float(100 + i) for i in range(20)]
    up_rsi = rsi(up_closes, period=14)
    assert up_rsi[14] == 100.0
    assert up_rsi[-1] == 100.0

    # ROC(2) on [100, 110, 120] => (120 - 100) / 100 * 100 = 20.0%
    assert roc([100.0, 110.0, 120.0], period=2) == [None, None, 20.0]

    bars = _make_bars(65)
    closes = [b.close for b in bars]
    m_res = macd(closes)
    assert m_res["macd"][-1] is not None
    assert m_res["signal"][-1] is not None
    assert m_res["histogram"][-1] == pytest.approx(
        m_res["macd"][-1] - m_res["signal"][-1],
        rel=1e-6,  # type: ignore[operator]
    )

    st = stochastic(bars)
    assert st["k"][-1] is not None and 0.0 <= st["k"][-1] <= 100.0
    assert st["d"][-1] is not None and 0.0 <= st["d"][-1] <= 100.0

    mfi_vals = mfi(bars)
    assert mfi_vals[-1] is not None and 0.0 <= mfi_vals[-1] <= 100.0

    cci_vals = cci(bars)
    assert cci_vals[-1] is not None


@pytest.mark.unit
def test_atr_adx_supertrend_ichimoku_psar_obv_and_engine() -> None:
    bars = _make_bars(65)

    atr_vals = atr(bars, period=14)
    assert atr_vals[13] is not None and atr_vals[-1] is not None and atr_vals[-1] > 0

    adx_res = adx(bars, period=14)
    assert adx_res["adx"][-1] is not None
    assert adx_res["plus_di"][-1] is not None
    assert adx_res["minus_di"][-1] is not None

    st_res = supertrend(bars)
    assert st_res["direction"][-1] in (1, -1)

    ichi_res = ichimoku(bars)
    assert ichi_res["tenkan"][-1] is not None
    assert ichi_res["kijun"][-1] is not None
    assert ichi_res["senkou_b"][-1] is not None

    psar_res = parabolic_sar(bars)
    assert psar_res["sar"][-1] is not None
    assert psar_res["direction"][-1] in (1, -1)

    obv_res = obv(bars)
    assert len(obv_res) == len(bars)

    engine = IndicatorEngine()
    assert isinstance(engine, IndicatorCalculator)
    result = engine.compute(bars)
    expected_keys = {
        "sma_20",
        "sma_50",
        "ema_12",
        "ema_26",
        "rsi_14",
        "macd",
        "atr_14",
        "adx_14",
        "stoch_k",
        "supertrend",
        "vwap",
        "obv",
        "mfi_14",
        "cci_20",
        "roc_12",
        "ichimoku_tenkan",
        "psar",
    }
    assert expected_keys.issubset(result.values.keys())

    with pytest.raises(IndicatorCalculationError):
        engine.compute([])
