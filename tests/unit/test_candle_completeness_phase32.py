"""Phase 32 tests for candle completeness, exclusion reporting, and timestamp/timezone integrity."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from scripts.standalone_analyze import analyze_file


def _make_rows(
    count: int = 80,
    *,
    is_closed_values: list[bool | None] | None = None,
    tz: timezone = UTC,
) -> list[dict[str, object]]:
    start = datetime(2026, 3, 1, 0, 0, tzinfo=tz)
    rows: list[dict[str, object]] = []
    price = 100.0
    for i in range(count):
        wiggle = 0.25 if i % 4 == 0 else 0.0
        o = price
        c = price + 0.8 - wiggle
        h = max(o, c) + 0.6
        low_p = min(o, c) - 0.5
        row: dict[str, object] = {
            "timestamp": (start + timedelta(hours=i)).isoformat(),
            "open": round(o, 4),
            "high": round(h, 4),
            "low": round(low_p, 4),
            "close": round(c, 4),
            "volume": 1000.0 + i * 20.0,
        }
        if is_closed_values is not None:
            row["is_closed"] = is_closed_values[i]
        rows.append(row)
        price = c
    return rows


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.unit
def test_confirmed_unverified_and_explicitly_incomplete_candles(tmp_path: Path) -> None:
    # 1. Fully confirmed historical candles
    conf_csv = tmp_path / "confirmed.csv"
    _write_csv(conf_csv, _make_rows(80, is_closed_values=[True] * 80))
    res_conf = analyze_file(conf_csv, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert res_conf["data_quality"]["latest_candle_status"] == "confirmed"
    assert res_conf["data_quality"]["total_excluded_candles"] == 0
    assert res_conf["signal"]["candle_confirmation_status"] == "confirmed_closed_candles"
    assert res_conf["signal"]["direction"] == "BUY"

    # 2. Explicitly incomplete latest candle -> excluded by default, or blocked if strict
    inc_csv = tmp_path / "incomplete.csv"
    _write_csv(inc_csv, _make_rows(80, is_closed_values=[True] * 79 + [False]))
    original_bytes = inc_csv.read_bytes()

    res_inc_excl = analyze_file(inc_csv, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert res_inc_excl["data_quality"]["excluded_incomplete_count"] == 1
    assert res_inc_excl["data_quality"]["total_excluded_candles"] == 1
    assert res_inc_excl["data_quality"]["valid_bars"] == 79
    assert res_inc_excl["data_quality"]["latest_candle_status"] == "confirmed_after_exclusion"
    assert inc_csv.read_bytes() == original_bytes  # Original uploaded file preserved

    res_inc_strict = analyze_file(
        inc_csv,
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        exclude_incomplete=False,
    )
    assert res_inc_strict["data_quality"]["valid"] is False
    assert res_inc_strict["data_quality"]["latest_candle_status"] == "incomplete"
    assert res_inc_strict["signal"]["direction"] == "NO_TRADE"

    # 3. Missing completeness metadata -> unverified by default; excluded or confirmed via options
    unv_csv = tmp_path / "unverified.csv"
    _write_csv(unv_csv, _make_rows(80))
    res_unv = analyze_file(unv_csv, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert res_unv["data_quality"]["latest_candle_status"] == "unverified"
    assert res_unv["signal"]["candle_confirmation_status"] == "unverified_latest_candle"

    res_unv_excl = analyze_file(
        unv_csv,
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        exclude_unverified_latest=True,
    )
    assert res_unv_excl["data_quality"]["excluded_unverified_count"] == 1
    assert res_unv_excl["data_quality"]["total_excluded_candles"] == 1
    assert res_unv_excl["data_quality"]["valid_bars"] == 79
    assert res_unv_excl["data_quality"]["latest_candle_status"] == "confirmed_after_exclusion"
    assert res_unv_excl["signal"]["candle_confirmation_status"] == "confirmed_closed_candles"

    res_user_conf = analyze_file(
        unv_csv,
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        confirm_latest_closed=True,
    )
    assert res_user_conf["data_quality"]["latest_candle_status"] == "confirmed"
    assert res_user_conf["signal"]["candle_confirmation_status"] == "confirmed_closed_candles"


@pytest.mark.unit
def test_single_candle_timezone_out_of_order_and_duplicates(tmp_path: Path) -> None:
    # Single-candle input
    one_csv = tmp_path / "one.csv"
    _write_csv(one_csv, _make_rows(1))
    res_one = analyze_file(one_csv)
    assert res_one["data_quality"]["valid"] is False
    assert res_one["signal"]["direction"] == "NO_TRADE"

    # Timezone-aware (+02:00) & out-of-order candles with incomplete latest moved to end after sort
    tz_plus2 = timezone(timedelta(hours=2))
    rows_tz = _make_rows(80, is_closed_values=[True] * 79 + [False], tz=tz_plus2)
    rows_shuffled = [rows_tz[-1], *reversed(rows_tz[:-1])]
    tz_csv = tmp_path / "tz_unsorted.csv"
    _write_csv(tz_csv, rows_shuffled)
    res_tz = analyze_file(tz_csv, symbol="BTCUSDT", asset_class="crypto", timeframe="1h")
    assert res_tz["data_quality"]["was_unsorted"] is True
    assert res_tz["data_quality"]["excluded_incomplete_count"] == 1
    assert res_tz["data_quality"]["end_timestamp"].endswith("+00:00")
    assert "UTC" in res_tz["data_quality"]["timezone_assumption"]

    # Duplicate candles rejected
    dup_rows = _make_rows(35)
    dup_rows[5]["timestamp"] = dup_rows[4]["timestamp"]
    dup_csv = tmp_path / "dup.csv"
    _write_csv(dup_csv, dup_rows)
    res_dup = analyze_file(dup_csv)
    assert res_dup["data_quality"]["valid"] is False
    assert res_dup["data_quality"]["duplicate_timestamps"] == 1
    assert res_dup["signal"]["direction"] == "NO_TRADE"
