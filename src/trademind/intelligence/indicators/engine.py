"""IndicatorEngine aggregating all 16 technical indicators into IndicatorResult."""

from __future__ import annotations

from trademind.core.exceptions import IndicatorCalculationError
from trademind.core.models import IndicatorResult, OHLCVBar
from trademind.intelligence.indicators.momentum import cci, macd, mfi, roc, rsi, stochastic
from trademind.intelligence.indicators.moving_averages import (
    bollinger_bands,
    ema,
    sma,
    vwap,
)
from trademind.intelligence.indicators.trend_volatility import (
    adx,
    atr,
    ichimoku,
    obv,
    parabolic_sar,
    supertrend,
)


def _last_float(series: list[float | None]) -> float | None:
    val = series[-1] if series else None
    return round(val, 6) if val is not None else None


class IndicatorEngine:
    """Computes a unified snapshot of all 16 technical indicators."""

    def compute(
        self,
        bars: list[OHLCVBar],
        params: dict[str, float | int] | None = None,
    ) -> IndicatorResult:
        """Compute latest indicator values from a chronological list of OHLCV bars."""
        if not bars:
            raise IndicatorCalculationError("Cannot compute indicators on empty bar list.")

        cfg = params or {}
        closes = [b.close for b in bars]

        sma_fast = _last_float(sma(closes, int(cfg.get("sma_fast", 20))))
        sma_slow = _last_float(sma(closes, int(cfg.get("sma_slow", 50))))
        ema_fast = _last_float(ema(closes, int(cfg.get("ema_fast", 12))))
        ema_slow = _last_float(ema(closes, int(cfg.get("ema_slow", 26))))
        rsi_val = _last_float(rsi(closes, int(cfg.get("rsi_period", 14))))
        macd_map = macd(closes)
        bb_map = bollinger_bands(closes)
        atr_val = _last_float(atr(bars, int(cfg.get("atr_period", 14))))
        adx_map = adx(bars, int(cfg.get("adx_period", 14)))
        stoch_map = stochastic(bars)
        st_map = supertrend(bars)
        vwap_val = _last_float(vwap(bars))
        obv_vals = obv(bars)
        mfi_val = _last_float(mfi(bars))
        cci_val = _last_float(cci(bars))
        roc_val = _last_float(roc(closes))
        ichi_map = ichimoku(bars)
        psar_map = parabolic_sar(bars)

        values: dict[str, float] = {}
        optional_pairs: list[tuple[str, float | int | None]] = [
            ("sma_20", sma_fast),
            ("sma_50", sma_slow),
            ("ema_12", ema_fast),
            ("ema_26", ema_slow),
            ("rsi_14", rsi_val),
            ("macd", _last_float(macd_map["macd"])),
            ("macd_signal", _last_float(macd_map["signal"])),
            ("macd_hist", _last_float(macd_map["histogram"])),
            ("bb_upper", _last_float(bb_map["upper"])),
            ("bb_middle", _last_float(bb_map["middle"])),
            ("bb_lower", _last_float(bb_map["lower"])),
            ("bb_bandwidth", _last_float(bb_map["bandwidth"])),
            ("atr_14", atr_val),
            ("adx_14", _last_float(adx_map["adx"])),
            ("plus_di", _last_float(adx_map["plus_di"])),
            ("minus_di", _last_float(adx_map["minus_di"])),
            ("stoch_k", _last_float(stoch_map["k"])),
            ("stoch_d", _last_float(stoch_map["d"])),
            ("supertrend", st_map["supertrend"][-1]),
            ("supertrend_dir", st_map["direction"][-1]),
            ("vwap", vwap_val),
            ("obv", obv_vals[-1] if obv_vals else None),
            ("mfi_14", mfi_val),
            ("cci_20", cci_val),
            ("roc_12", roc_val),
            ("ichimoku_tenkan", _last_float(ichi_map["tenkan"])),
            ("ichimoku_kijun", _last_float(ichi_map["kijun"])),
            ("ichimoku_senkou_a", _last_float(ichi_map["senkou_a"])),
            ("ichimoku_senkou_b", _last_float(ichi_map["senkou_b"])),
            ("psar", psar_map["sar"][-1]),
            ("psar_dir", psar_map["direction"][-1]),
        ]
        for key, val in optional_pairs:
            if val is not None:
                values[key] = round(float(val), 6)

        latest = bars[-1]
        return IndicatorResult(
            name="indicator_suite",
            symbol=latest.symbol,
            timeframe=latest.timeframe,
            timestamp=latest.timestamp,
            values=values,
        )
