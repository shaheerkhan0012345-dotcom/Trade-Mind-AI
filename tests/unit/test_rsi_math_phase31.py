"""Phase 31 independent mathematical tests for calc_rsi in scripts/standalone_analyze.py."""

from __future__ import annotations

import math

import pytest
from scripts.standalone_analyze import calc_rsi


@pytest.mark.unit
def test_rsi_constant_prices_returns_neutral_50() -> None:
    flat = [100.0] * 25
    out = calc_rsi(flat, period=14)
    assert out[:14] == [None] * 14
    assert all(val == 50.0 for val in out[14:])


@pytest.mark.unit
def test_rsi_only_upward_and_only_downward_movements() -> None:
    up = [100.0 + i for i in range(20)]
    out_up = calc_rsi(up, period=14)
    assert out_up[:14] == [None] * 14
    assert all(val == 100.0 for val in out_up[14:])

    dn = [200.0 - i for i in range(20)]
    out_dn = calc_rsi(dn, period=14)
    assert out_dn[:14] == [None] * 14
    assert all(val == 0.0 for val in out_dn[14:])


@pytest.mark.unit
def test_rsi_manual_wilder_reference_values_and_chronology() -> None:
    # Manually verified period=3 Wilder's RSI:
    # Changes: +2, -1, +3, -1, +3
    # idx 3: avg_gain=5/3, avg_loss=1/3 -> RS=5 -> RSI = 100 - 100/6 = 83.33333333333333
    # idx 4: avg_gain=10/9, avg_loss=5/9 -> RS=2 -> RSI = 100 - 100/3 = 66.66666666666667
    # idx 5: avg_gain=47/27, avg_loss=10/27 -> RS=4.7 -> RSI = 100 - 100/5.7 = 82.45614035087719
    closes = [100.0, 102.0, 101.0, 104.0, 103.0, 106.0]
    out = calc_rsi(closes, period=3)
    assert out[:3] == [None, None, None]
    assert math.isclose(out[3] or 0.0, 100.0 - 100.0 / 6.0, rel_tol=1e-12)
    assert math.isclose(out[4] or 0.0, 100.0 - 100.0 / 3.0, rel_tol=1e-12)
    assert math.isclose(out[5] or 0.0, 100.0 - 100.0 / 5.7, rel_tol=1e-12)

    # Reversing chronological order produces a distinct result
    rev = calc_rsi(list(reversed(closes)), period=3)
    assert rev[-1] != out[-1]
    assert all(0.0 <= v <= 100.0 for v in out if v is not None)
    assert all(0.0 <= v <= 100.0 for v in rev if v is not None)


@pytest.mark.unit
def test_rsi_insufficient_data_and_invalid_period() -> None:
    assert calc_rsi([], period=14) == []
    assert calc_rsi([100.0] * 14, period=14) == [None] * 14
    assert calc_rsi([100.0] * 20, period=0) == [None] * 20
