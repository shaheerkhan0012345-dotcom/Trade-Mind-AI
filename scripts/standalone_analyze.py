"""TradeMind AI — Standalone Quantitative Trading Analysis Engine (Stdlib Only).

Evaluates user-supplied OHLCV CSV/JSON datasets completely offline using
Python 3.11+ standard library only (zero third-party dependencies, no MCP,
no internet access, no API keys required).

Supports:
- CSV and JSON OHLCV candle ingestion with flexible column/schema aliases
- Strict data validation without silent repair of invalid bars
- Technical indicators (SMA, EMA, RSI, MACD, ATR, ADX, Bollinger Bands)
- Market structure (swings, HH/HL/LH/LL, BOS, CHoCH, S/R, volume)
- Evaluation of the 6 TradeMind strategy families
- BUY / SELL / NO_TRADE signal generation with R:R and risk-sizing checks
- Structured JSON + human-readable Markdown report output
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SUPPORTED_MARKETS = frozenset({"crypto", "forex", "equity", "index", "commodity"})
MAX_SAFE_PRICE = 1e15
MIN_SAFE_PRICE = 1e-12
MAX_SAFE_VOLUME = 1e18
MARKET_ALIASES: dict[str, str] = {
    "crypto": "crypto",
    "cryptocurrency": "crypto",
    "forex": "forex",
    "fx": "forex",
    "equity": "equity",
    "equities": "equity",
    "stock": "equity",
    "stocks": "equity",
    "index": "index",
    "indices": "index",
    "commodity": "commodity",
    "commodities": "commodity",
}
MIN_BARS_FOR_ANALYSIS = 30
MIN_RISK_REWARD = 1.5

_CRYPTO_QUOTES = ("USDT", "USDC", "BUSD", "BTC", "ETH")
_FX_CURRENCIES = frozenset({"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD"})
_INDEX_TOKENS = frozenset(
    {"SPX500", "US500", "SPX", "GSPC", "NDX", "NAS100", "US30", "DJI", "DAX", "UK100"}
)
_COMMODITY_TOKENS = frozenset(
    {"XAUUSD", "XAGUSD", "WTI", "BRENT", "USOIL", "UKOIL", "GC", "SI", "CL", "NG"}
)


def normalize_market_name(raw: str) -> str:
    """Normalize market category aliases into canonical AssetClass strings."""
    norm = MARKET_ALIASES.get(raw.strip().lower())
    if norm is None:
        raise ValueError(f"Unsupported market '{raw}'. Supported: {sorted(SUPPORTED_MARKETS)}")
    return norm


def suggest_market_from_symbol(symbol: str) -> dict[str, Any]:
    """Suggest a market category from a symbol while flagging any ambiguity."""
    sym = symbol.strip().upper().replace("/", "").replace("-", "")
    if not sym or sym == "UNKNOWN":
        return {
            "suggested_market": None,
            "confidence": "none",
            "ambiguous": True,
            "possible_markets": sorted(SUPPORTED_MARKETS),
            "note": "Symbol is unknown; specify --market explicitly.",
        }
    if sym in _COMMODITY_TOKENS:
        ambiguous = sym in {"XAUUSD", "XAGUSD"}
        return {
            "suggested_market": "commodity",
            "confidence": "medium" if ambiguous else "high",
            "ambiguous": ambiguous,
            "possible_markets": ["commodity", "forex"] if ambiguous else ["commodity"],
            "note": (
                (
                    f"{sym} may represent spot metal, CFD, or futures contract; "
                    "confirm --market and contract specs."
                )
                if ambiguous
                else f"{sym} identified as commodity benchmark/contract."
            ),
        }
    if sym in _INDEX_TOKENS or sym.startswith("^"):
        return {
            "suggested_market": "index",
            "confidence": "medium",
            "ambiguous": True,
            "possible_markets": ["index"],
            "note": f"{sym} may be a non-tradable cash index, ETF proxy, or index CFD/future.",
        }
    if any(sym.endswith(q) and len(sym) > len(q) for q in _CRYPTO_QUOTES):
        return {
            "suggested_market": "crypto",
            "confidence": "high",
            "ambiguous": False,
            "possible_markets": ["crypto"],
            "note": f"{sym} matches a cryptocurrency trading pair.",
        }
    if len(sym) == 6 and sym[:3] in _FX_CURRENCIES and sym[3:] in _FX_CURRENCIES:
        return {
            "suggested_market": "forex",
            "confidence": "high",
            "ambiguous": False,
            "possible_markets": ["forex"],
            "note": f"{sym} matches a 6-character G10 forex pair ({sym[:3]}/{sym[3:]}).",
        }
    if sym.isalpha() and 1 <= len(sym) <= 5:
        return {
            "suggested_market": "equity",
            "confidence": "medium",
            "ambiguous": True,
            "possible_markets": ["equity", "index"],
            "note": (
                f"{sym} looks like an equity ticker (or ETF proxy); confirm --market explicitly."
            ),
        }
    return {
        "suggested_market": None,
        "confidence": "low",
        "ambiguous": True,
        "possible_markets": sorted(SUPPORTED_MARKETS),
        "note": f"Could not unambiguously classify '{symbol}'; specify --market explicitly.",
    }


def get_market_context(
    asset_class: str,
    symbol: str,
    instrument_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return market-specific operational rules, precision, and session metadata."""
    meta = dict(instrument_meta or {})
    sym = symbol.strip().upper().replace("/", "")
    if asset_class == "crypto":
        return {
            "trading_schedule": "24/7 continuous",
            "price_precision": meta.get("price_precision"),
            "notes": [
                "24/7 continuous market; candle values are exchange-specific.",
                (
                    "Spot/perp precision varies by pair; supply price_precision "
                    "if exact tick rounding is needed."
                ),
            ],
        }
    if asset_class == "forex":
        is_jpy = "JPY" in sym
        pip_size = meta.get("pip_size")
        if (
            pip_size is None
            and len(sym) == 6
            and sym[:3] in _FX_CURRENCIES
            and sym[3:] in _FX_CURRENCIES
        ):
            pip_size = 0.01 if is_jpy else 0.0001
        pipette_size = (pip_size / 10.0) if isinstance(pip_size, (int, float)) else None
        return {
            "trading_schedule": "Sun 22:00 UTC - Fri 22:00 UTC (Sydney/Tokyo/London/NY)",
            "pair": f"{sym[:3]}/{sym[3:]}" if len(sym) == 6 else symbol,
            "pip_size": pip_size,
            "pipette_size": pipette_size,
            "pip_value_per_lot": meta.get("pip_value_per_lot"),
            "notes": [
                "OTC forex closes Fri 22:00 - Sun 22:00 UTC; weekend gaps are expected.",
                (
                    "OHLCV bars omit live bid/ask spreads; spread widens around "
                    "rollover and macro events."
                ),
                (
                    "Tick volume is broker-specific and treated as unreliable for "
                    "volume-gated strategies."
                ),
            ],
        }
    if asset_class == "equity":
        return {
            "trading_schedule": "Exchange trading hours (e.g. NYSE/NASDAQ 14:30-21:00 UTC)",
            "price_precision": meta.get("price_precision", 2),
            "notes": [
                "Overnight, weekend, and exchange-holiday gaps are expected.",
                (
                    "Uploaded CSVs may reflect unadjusted or split/dividend-adjusted "
                    "prices; verify corporate actions."
                ),
                "Exchange volume is supported when provided in the uploaded dataset.",
            ],
        }
    if asset_class == "index":
        return {
            "trading_schedule": "Cash index exchange hours (or ~23h/5d for index futures/CFDs)",
            "instrument_kind": meta.get("instrument_kind", "unspecified_index_or_cfd"),
            "contract_multiplier": meta.get("contract_multiplier"),
            "notes": [
                (
                    "Distinguish non-tradable cash index series from tradable CFDs, "
                    "ETFs, or index futures."
                ),
                (
                    "Contract multiplier / point value must be supplied for "
                    "CFD/futures position sizing."
                ),
            ],
        }
    return {
        "trading_schedule": "Spot/futures ~23h/5d with daily maintenance & weekend closure",
        "instrument_kind": meta.get("instrument_kind", "unspecified_spot_futures_or_cfd"),
        "contract_multiplier": meta.get("contract_multiplier"),
        "notes": [
            "Distinguish spot benchmarks, CFDs, and futures contracts.",
            (
                "Futures contracts carry expiry and rollover basis risk; "
                "contract specs are never invented."
            ),
        ],
    }


_TIMEFRAME_SECONDS: dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
    "1w": 604800,
}

_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "timestamp": (
        "timestamp",
        "time",
        "date",
        "datetime",
        "open_time",
        "open_time_ms",
        "timestamp_ms",
        "time_ms",
        "ts_ms",
        "open_timestamp",
        "t",
        "ts",
    ),
    "close_timestamp": (
        "close_time_ms",
        "close_time",
        "close_timestamp",
        "end_time",
        "end_time_ms",
    ),
    "open": ("open", "o", "open_price"),
    "high": ("high", "h", "high_price"),
    "low": ("low", "l", "low_price"),
    "close": ("close", "c", "close_price", "price", "adj_close", "adj close"),
    "volume": ("volume", "vol", "v", "base_volume", "quote_volume"),
    "is_closed": ("is_closed", "closed", "complete", "is_complete", "confirmed"),
}


@dataclass(frozen=True, slots=True)
class OHLCVRow:
    """Validated OHLCV candle bar."""

    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    is_closed: bool | None = None


@dataclass(slots=True)
class DataQualityReport:
    """Validation findings for an uploaded OHLCV dataset."""

    valid: bool
    input_format: str
    total_rows: int = 0
    valid_bars: int = 0
    invalid_rows: int = 0
    duplicate_timestamps: int = 0
    was_unsorted: bool = False
    gap_count: int = 0
    expected_session_gaps: int = 0
    unexpected_gaps: int = 0
    gap_severity: str = "none"
    volume_available: bool = True
    latest_candle_status: str = "unknown"
    excluded_incomplete_count: int = 0
    excluded_unverified_count: int = 0
    total_excluded_candles: int = 0
    timezone_assumption: str = (
        "All timestamps are normalized to UTC; naive timestamps are assumed UTC."
    )
    start_timestamp: str | None = None
    end_timestamp: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _parse_bool_optional(raw: Any) -> tuple[bool, bool | None]:
    """Return (valid_parse, parsed_bool_or_None)."""
    if raw is None:
        return True, None
    if isinstance(raw, bool):
        return True, raw
    text = str(raw).strip().lower()
    if not text:
        return True, None
    if text in {"true", "1", "yes", "y"}:
        return True, True
    if text in {"false", "0", "no", "n"}:
        return True, False
    return False, None


def _parse_timestamp(raw: Any) -> datetime | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        if not math.isfinite(float(raw)):
            return None
        val = float(raw)
        # Heuristic: > 1e12 is milliseconds
        if abs(val) > 1e12:
            val /= 1000.0
        try:
            return datetime.fromtimestamp(val, tz=UTC)
        except (OSError, OverflowError, ValueError):
            return None
    text = str(raw).strip()
    if not text:
        return None
    if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
        return _parse_timestamp(int(text))
    try:
        num = float(text)
        return _parse_timestamp(num)
    except ValueError:
        pass
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S"):
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)


def _parse_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        val = float(text)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _resolve_field(row: dict[str, Any], canonical: str) -> tuple[bool, Any]:
    lowered = {str(k).strip().lower(): v for k, v in row.items()}
    for alias in _COLUMN_ALIASES[canonical]:
        if alias in lowered:
            return True, lowered[alias]
    return False, None


def _load_raw_records(path: Path) -> tuple[str, list[dict[str, Any]], list[str]]:
    suffix = path.suffix.lower()
    fmt_guess = suffix.lstrip(".") or "unknown"
    try:
        raw_bytes = path.read_bytes()
    except FileNotFoundError:
        return fmt_guess, [], [f"Input file not found: '{path}'."]
    except (IsADirectoryError, PermissionError, OSError) as exc:
        return fmt_guess, [], [f"Cannot read input file '{path}': {exc}"]

    if not raw_bytes.strip():
        return fmt_guess, [], ["Input file is empty."]
    if b"\x00" in raw_bytes:
        return fmt_guess, [], ["Input appears to be binary data rather than UTF-8 CSV or JSON."]

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return fmt_guess, [], [f"File encoding error (expected UTF-8 text): {exc}"]

    if suffix == ".json" or text.lstrip().startswith(("[", "{")):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            return "json", [], [f"Invalid JSON syntax: {exc}"]

        rows: list[Any] | None = None
        if isinstance(payload, list):
            rows = payload
        elif isinstance(payload, dict):
            for key in ("candles", "data", "ohlcv", "bars", "rows"):
                if isinstance(payload.get(key), list):
                    rows = payload[key]
                    break
            if rows is None and all(isinstance(v, list) for v in payload.values() if v is not None):
                # Columnar JSON dict
                keys = list(payload.keys())
                lengths = {len(payload[k]) for k in keys if isinstance(payload[k], list)}
                if len(lengths) == 1:
                    n = next(iter(lengths))
                    rows = [{k: payload[k][i] for k in keys} for i in range(n)]
        if rows is None:
            return "json", [], ["Unsupported JSON structure: expected list of OHLCV records."]

        dict_rows: list[dict[str, Any]] = []
        for idx, item in enumerate(rows):
            if isinstance(item, dict):
                dict_rows.append(item)
            elif isinstance(item, list) and len(item) >= 5:
                dict_rows.append(
                    {
                        "timestamp": item[0],
                        "open": item[1],
                        "high": item[2],
                        "low": item[3],
                        "close": item[4],
                        "volume": item[5] if len(item) > 5 else 0.0,
                    }
                )
            else:
                return "json", [], [f"Unsupported JSON candle entry at index {idx}."]
        return "json", dict_rows, []

    # CSV fallback
    try:
        reader = csv.DictReader(text.splitlines())
        fieldnames = reader.fieldnames
        if fieldnames is None:
            return "csv", [], ["CSV header row is missing."]
        if len(fieldnames) == 1 and any(sep in fieldnames[0] for sep in (";", "\t", "|")):
            return (
                "csv",
                [],
                [
                    "CSV appears to use a non-comma delimiter (';', tab, or '|'); "
                    "expected comma ','."
                ],
            )
        return "csv", list(reader), []
    except csv.Error as exc:
        return "csv", [], [f"Malformed CSV syntax: {exc}"]


def load_and_validate_ohlcv(
    path: Path,
    *,
    timeframe: str = "1h",
    asset_class: str = "crypto",
    confirm_latest_closed: bool | None = None,
    exclude_unverified_latest: bool = False,
    exclude_incomplete: bool = True,
) -> tuple[list[OHLCVRow], DataQualityReport]:
    """Load CSV or JSON OHLCV data and validate strictly without silent repair."""
    fmt, raw_rows, parse_errors = _load_raw_records(path)
    quality = DataQualityReport(valid=False, input_format=fmt, total_rows=len(raw_rows))
    if parse_errors:
        quality.errors.extend(parse_errors)
        return [], quality
    if not raw_rows:
        quality.errors.append("Dataset contains zero candle rows.")
        return [], quality

    valid_rows: list[OHLCVRow] = []
    seen_ts: set[datetime] = set()
    missing_vol_count = 0

    expected_sec = _TIMEFRAME_SECONDS.get(timeframe.lower())
    for idx, raw in enumerate(raw_rows, start=1):
        has_ts, raw_ts = _resolve_field(raw, "timestamp")
        has_close_ts, raw_close_ts = _resolve_field(raw, "close_timestamp")
        has_o, raw_o = _resolve_field(raw, "open")
        has_h, raw_h = _resolve_field(raw, "high")
        has_l, raw_l = _resolve_field(raw, "low")
        has_c, raw_c = _resolve_field(raw, "close")
        has_v, raw_v = _resolve_field(raw, "volume")
        has_closed, raw_closed = _resolve_field(raw, "is_closed")

        if not (has_ts and has_o and has_h and has_l and has_c):
            quality.invalid_rows += 1
            quality.errors.append(f"Row {idx}: missing required OHLC/timestamp columns.")
            continue

        ts = _parse_timestamp(raw_ts)
        o_val = _parse_float(raw_o)
        h_val = _parse_float(raw_h)
        l_val = _parse_float(raw_l)
        c_val = _parse_float(raw_c)

        if ts is None or o_val is None or h_val is None or l_val is None or c_val is None:
            quality.invalid_rows += 1
            quality.errors.append(f"Row {idx}: invalid or missing timestamp/OHLC numeric value.")
            continue

        if o_val <= 0 or h_val <= 0 or l_val <= 0 or c_val <= 0:
            quality.invalid_rows += 1
            quality.errors.append(f"Row {idx}: OHLC prices must be strictly positive.")
            continue

        if (
            o_val > MAX_SAFE_PRICE
            or h_val > MAX_SAFE_PRICE
            or l_val > MAX_SAFE_PRICE
            or c_val > MAX_SAFE_PRICE
            or o_val < MIN_SAFE_PRICE
            or h_val < MIN_SAFE_PRICE
            or l_val < MIN_SAFE_PRICE
            or c_val < MIN_SAFE_PRICE
        ):
            quality.invalid_rows += 1
            quality.errors.append(
                f"Row {idx}: OHLC price magnitude outside numeric safety bounds "
                f"[{MIN_SAFE_PRICE}, {MAX_SAFE_PRICE}]."
            )
            continue

        if h_val < l_val or h_val < max(o_val, c_val) or l_val > min(o_val, c_val):
            quality.invalid_rows += 1
            quality.errors.append(
                f"Row {idx}: OHLC inconsistency (H={h_val}, L={l_val}, O={o_val}, C={c_val})."
            )
            continue

        if not has_v or raw_v is None or str(raw_v).strip() == "":
            missing_vol_count += 1
            v_val = 0.0
        else:
            parsed_v = _parse_float(raw_v)
            if parsed_v is None or parsed_v < 0 or parsed_v > MAX_SAFE_VOLUME:
                quality.invalid_rows += 1
                quality.errors.append(f"Row {idx}: negative, overflow, or invalid volume value.")
                continue
            v_val = parsed_v

        closed_ok, closed_val = _parse_bool_optional(raw_closed) if has_closed else (True, None)
        if not closed_ok:
            quality.invalid_rows += 1
            quality.errors.append(f"Row {idx}: invalid completeness flag {raw_closed!r}.")
            continue

        if has_close_ts and raw_close_ts is not None and str(raw_close_ts).strip() != "":
            close_ts = _parse_timestamp(raw_close_ts)
            if close_ts is None or close_ts < ts:
                quality.invalid_rows += 1
                quality.errors.append(f"Row {idx}: invalid close timestamp {raw_close_ts!r}.")
                continue
            if (
                expected_sec
                and (close_ts - ts).total_seconds() < expected_sec * 0.85
                and closed_val is not True
            ):
                closed_val = False

        if ts in seen_ts:
            quality.duplicate_timestamps += 1
            quality.errors.append(f"Row {idx}: duplicate candle timestamp {ts.isoformat()}.")
            continue
        seen_ts.add(ts)
        valid_rows.append(
            OHLCVRow(
                timestamp=ts,
                open=o_val,
                high=h_val,
                low=l_val,
                close=c_val,
                volume=v_val,
                is_closed=closed_val,
            )
        )

    if quality.invalid_rows > 0 or quality.duplicate_timestamps > 0:
        # Never silently repair invalid data; cap error list verbosity
        if len(quality.errors) > 15:
            extra = len(quality.errors) - 15
            quality.errors = [*quality.errors[:15], f"... and {extra} more validation error(s)."]
        return [], quality

    # Check chronological order
    timestamps = [r.timestamp for r in valid_rows]
    if timestamps != sorted(timestamps):
        quality.was_unsorted = True
        quality.warnings.append(
            "Input candles were not sorted chronologically; sorted ascending by timestamp."
        )
        valid_rows.sort(key=lambda r: r.timestamp)

    # Completeness evaluation on sorted bars (never mutate original input file)
    if confirm_latest_closed is False and valid_rows:
        last_r = valid_rows[-1]
        valid_rows[-1] = OHLCVRow(
            timestamp=last_r.timestamp,
            open=last_r.open,
            high=last_r.high,
            low=last_r.low,
            close=last_r.close,
            volume=last_r.volume,
            is_closed=False,
        )

    explicit_incomplete = [r for r in valid_rows if r.is_closed is False]
    if explicit_incomplete:
        if exclude_incomplete:
            valid_rows = [r for r in valid_rows if r.is_closed is not False]
            quality.excluded_incomplete_count = len(explicit_incomplete)
            quality.warnings.append(
                f"Excluded {quality.excluded_incomplete_count} explicitly incomplete candle(s)."
            )
        else:
            quality.latest_candle_status = "incomplete"
            quality.errors.append(
                "Explicitly incomplete candle(s) present and exclude_incomplete=False; "
                "cannot generate confirmed signal."
            )
            quality.valid_bars = len(valid_rows)
            return valid_rows, quality

    if valid_rows:
        latest = valid_rows[-1]
        if latest.is_closed is True or confirm_latest_closed is True:
            quality.latest_candle_status = (
                "confirmed_after_exclusion"
                if quality.excluded_incomplete_count > 0
                else "confirmed"
            )
        elif exclude_unverified_latest:
            valid_rows = valid_rows[:-1]
            quality.excluded_unverified_count = 1
            quality.latest_candle_status = "confirmed_after_exclusion"
            quality.warnings.append("Excluded 1 unverified latest candle from calculations.")
        else:
            quality.latest_candle_status = "unverified"
            quality.warnings.append(
                "Latest candle completeness is unverified (no is_closed/confirmed field); "
                "use --exclude-unverified-latest or --confirm-latest-closed."
            )
    else:
        quality.latest_candle_status = "incomplete"

    quality.total_excluded_candles = (
        quality.excluded_incomplete_count + quality.excluded_unverified_count
    )

    if not valid_rows:
        quality.errors.append(
            f"Insufficient history: 0 valid bars remaining after excluding "
            f"{quality.total_excluded_candles} incomplete/unverified candle(s)."
        )
        return [], quality

    quality.valid_bars = len(valid_rows)
    quality.start_timestamp = valid_rows[0].timestamp.isoformat()
    quality.end_timestamp = valid_rows[-1].timestamp.isoformat()

    if missing_vol_count == len(valid_rows) or all(r.volume == 0.0 for r in valid_rows):
        quality.volume_available = False
        quality.warnings.append(
            "Volume is missing or zero across all candles; volume-dependent strategies disabled."
        )
    elif missing_vol_count > 0:
        quality.warnings.append(
            f"{missing_vol_count} candle(s) omitted volume and defaulted to 0.0."
        )

    if asset_class in {"forex", "index"}:
        quality.volume_available = False
        quality.warnings.append(
            f"Volume for '{asset_class}' is tick/proxy volume and treated as unreliable."
        )

    # Timeframe consistency / session-aware gap detection
    max_gap_mult = 0.0
    if expected_sec and len(valid_rows) >= 2:
        for i in range(1, len(valid_rows)):
            prev_ts = valid_rows[i - 1].timestamp
            curr_ts = valid_rows[i].timestamp
            delta = (curr_ts - prev_ts).total_seconds()
            if delta > expected_sec * 1.5:
                quality.gap_count += 1
                is_expected_closure = False
                if asset_class != "crypto":
                    # Weekend closure (Fri -> Sun/Mon) or overnight/daily session break
                    spans_weekend = prev_ts.weekday() == 4 and curr_ts.weekday() in {6, 0}
                    is_overnight_break = expected_sec <= 14400 and delta <= 64800
                    is_expected_closure = spans_weekend or is_overnight_break
                if is_expected_closure:
                    quality.expected_session_gaps += 1
                else:
                    quality.unexpected_gaps += 1
                    max_gap_mult = max(max_gap_mult, delta / expected_sec)
        if quality.unexpected_gaps > 0:
            gap_ratio = quality.unexpected_gaps / max(len(valid_rows) - 1, 1)
            if quality.unexpected_gaps >= 3 or gap_ratio > 0.10 or max_gap_mult > 10.0:
                quality.gap_severity = "substantial"
                quality.errors.append(
                    f"Substantial missing candle intervals detected "
                    f"({quality.unexpected_gaps} unexpected gap(s), max={max_gap_mult:.1f}x "
                    f"{timeframe}); refusing signal generation on fragmented data."
                )
            else:
                quality.gap_severity = "minor"
                quality.warnings.append(
                    f"Detected {quality.unexpected_gaps} minor unexpected timestamp gap(s) "
                    f"exceeding 1.5x {timeframe} interval (max={max_gap_mult:.1f}x)."
                )
        if quality.expected_session_gaps > 0:
            quality.warnings.append(
                f"Observed {quality.expected_session_gaps} expected session/weekend closure gap(s) "
                f"for '{asset_class}'."
            )

    # Extreme price magnitude / outlier consistency checks (asset-agnostic)
    if len(valid_rows) >= 2:
        med_close = statistics.median(r.close for r in valid_rows)
        for idx_bar, bar in enumerate(valid_rows, start=1):
            if med_close > 0 and (bar.high / med_close > 50.0 or bar.low / med_close < 0.02):
                quality.errors.append(
                    f"Extreme price outlier at bar {idx_bar}: H={bar.high}, L={bar.low} vs "
                    f"dataset median {med_close:.6g}."
                )
                break
            if (bar.high - bar.low) / bar.close > 0.80:
                quality.errors.append(
                    f"Extreme single-bar range (>80% of close) at bar {idx_bar}: "
                    f"H={bar.high}, L={bar.low}, C={bar.close}."
                )
                break
            if idx_bar > 1:
                prev_c = valid_rows[idx_bar - 2].close
                jump = bar.close / prev_c if prev_c > 0 else 0.0
                if jump > 10.0 or jump < 0.1:
                    quality.errors.append(
                        f"Extreme bar-to-bar close jump ({jump:.2f}x) at bar {idx_bar}."
                    )
                    break

    if quality.errors:
        return valid_rows, quality

    if len(valid_rows) < MIN_BARS_FOR_ANALYSIS:
        quality.errors.append(
            f"Insufficient history: {len(valid_rows)} valid bars "
            f"(< {MIN_BARS_FOR_ANALYSIS} minimum)."
        )
        return valid_rows, quality

    if len(valid_rows) < 50:
        quality.warnings.append("Fewer than 50 bars available; EMA-50 and EMA-200 are unavailable.")
    elif len(valid_rows) < 200:
        quality.warnings.append("Fewer than 200 bars available; EMA-200 is unavailable.")

    quality.valid = True
    return valid_rows, quality


# ---------------------------------------------------------------------------
# Pure-stdlib technical indicators (matching src/trademind/intelligence/indicators)
# ---------------------------------------------------------------------------


def calc_sma(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period < 1 or len(values) < period:
        return out
    window_sum = sum(values[:period])
    out[period - 1] = window_sum / period
    for i in range(period, len(values)):
        window_sum += values[i] - values[i - period]
        out[i] = window_sum / period
    return out


def calc_ema(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period < 1 or len(values) < period:
        return out
    alpha = 2.0 / (period + 1.0)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * alpha + prev * (1.0 - alpha)
        out[i] = prev
    return out


def calc_bollinger(
    values: list[float], period: int = 20, mult: float = 2.0
) -> dict[str, list[float | None]]:
    mid = calc_sma(values, period)
    upper: list[float | None] = [None] * len(values)
    lower: list[float | None] = [None] * len(values)
    bandwidth: list[float | None] = [None] * len(values)
    for i in range(period - 1, len(values)):
        m = mid[i]
        assert m is not None
        win = values[i - period + 1 : i + 1]
        sd = math.sqrt(sum((x - m) ** 2 for x in win) / period)
        up = m + mult * sd
        lo = m - mult * sd
        upper[i] = up
        lower[i] = lo
        bandwidth[i] = (up - lo) / m if m != 0 else 0.0
    return {"upper": upper, "middle": mid, "lower": lower, "bandwidth": bandwidth}


def _rsi_from_averages(avg_gain: float, avg_loss: float) -> float:
    """Compute bounded [0, 100] RSI using neutral=50.0 when both averages are zero."""
    if avg_gain <= 0.0 and avg_loss <= 0.0:
        return 50.0
    if avg_loss <= 0.0:
        return 100.0
    if avg_gain <= 0.0:
        return 0.0
    rs = avg_gain / avg_loss
    return max(0.0, min(100.0, 100.0 - (100.0 / (1.0 + rs))))


def calc_rsi(closes: list[float], period: int = 14) -> list[float | None]:
    """Wilder's smoothed RSI with neutral=50.0 convention for unchanged prices."""
    n = len(closes)
    out: list[float | None] = [None] * n
    if n <= period or period < 1:
        return out
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, n)]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, n)]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    out[period] = _rsi_from_averages(avg_gain, avg_loss)
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i + 1] = _rsi_from_averages(avg_gain, avg_loss)
    return out


def calc_macd(
    closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> dict[str, list[float | None]]:
    f_ema = calc_ema(closes, fast)
    s_ema = calc_ema(closes, slow)
    n = len(closes)
    macd_line: list[float | None] = [None] * n
    valid_vals: list[float] = []
    valid_idx: list[int] = []
    for i in range(n):
        fv, sv = f_ema[i], s_ema[i]
        if fv is not None and sv is not None:
            val = fv - sv
            macd_line[i] = val
            valid_vals.append(val)
            valid_idx.append(i)
    sig_compact = calc_ema(valid_vals, signal)
    sig_line: list[float | None] = [None] * n
    hist: list[float | None] = [None] * n
    for idx, sv in zip(valid_idx, sig_compact, strict=True):
        if sv is not None:
            mv = macd_line[idx]
            assert mv is not None
            sig_line[idx] = sv
            hist[idx] = mv - sv
    return {"macd": macd_line, "signal": sig_line, "histogram": hist}


def _true_ranges(bars: list[OHLCVRow]) -> list[float]:
    if not bars:
        return []
    tr = [bars[0].high - bars[0].low]
    for i in range(1, len(bars)):
        pc = bars[i - 1].close
        tr.append(max(bars[i].high - bars[i].low, abs(bars[i].high - pc), abs(bars[i].low - pc)))
    return tr


def calc_atr(bars: list[OHLCVRow], period: int = 14) -> list[float | None]:
    n = len(bars)
    out: list[float | None] = [None] * n
    if n < period or period < 1:
        return out
    tr = _true_ranges(bars)
    prev = sum(tr[:period]) / period
    out[period - 1] = prev
    for i in range(period, n):
        prev = (prev * (period - 1) + tr[i]) / period
        out[i] = prev
    return out


def calc_adx(bars: list[OHLCVRow], period: int = 14) -> dict[str, list[float | None]]:
    n = len(bars)
    p_di: list[float | None] = [None] * n
    m_di: list[float | None] = [None] * n
    adx_vals: list[float | None] = [None] * n
    if n < 2 * period:
        return {"plus_di": p_di, "minus_di": m_di, "adx": adx_vals}
    tr = _true_ranges(bars)
    p_dm = [0.0] * n
    m_dm = [0.0] * n
    for i in range(1, n):
        up = bars[i].high - bars[i - 1].high
        dn = bars[i - 1].low - bars[i].low
        if up > dn and up > 0:
            p_dm[i] = up
        if dn > up and dn > 0:
            m_dm[i] = dn
    sm_tr = sum(tr[1 : period + 1])
    sm_p = sum(p_dm[1 : period + 1])
    sm_m = sum(m_dm[1 : period + 1])
    dx_list: list[float] = []
    for i in range(period, n):
        if i > period:
            sm_tr = sm_tr - (sm_tr / period) + tr[i]
            sm_p = sm_p - (sm_p / period) + p_dm[i]
            sm_m = sm_m - (sm_m / period) + m_dm[i]
        pv = (100.0 * sm_p / sm_tr) if sm_tr > 0 else 0.0
        mv = (100.0 * sm_m / sm_tr) if sm_tr > 0 else 0.0
        p_di[i] = pv
        m_di[i] = mv
        denom = pv + mv
        dx = (100.0 * abs(pv - mv) / denom) if denom > 0 else 0.0
        dx_list.append(dx)
        if len(dx_list) == period:
            adx_vals[i] = sum(dx_list) / period
        elif len(dx_list) > period:
            prev_adx = adx_vals[i - 1]
            assert prev_adx is not None
            adx_vals[i] = (prev_adx * (period - 1) + dx) / period
    return {"plus_di": p_di, "minus_di": m_di, "adx": adx_vals}


# ---------------------------------------------------------------------------
# Market Structure, S/R, and Volume Analysis
# ---------------------------------------------------------------------------


def analyze_structure(bars: list[OHLCVRow], left_right: int = 3) -> dict[str, Any]:
    """Detect causal swing highs/lows, structure labels, BOS/CHoCH, and S/R levels."""
    swing_highs: list[dict[str, Any]] = []
    swing_lows: list[dict[str, Any]] = []
    n = len(bars)

    for i in range(left_right, n - left_right):
        win = bars[i - left_right : i + left_right + 1]
        if bars[i].high == max(b.high for b in win):
            swing_highs.append(
                {"index": i, "price": bars[i].high, "ts": bars[i].timestamp.isoformat()}
            )
        if bars[i].low == min(b.low for b in win):
            swing_lows.append(
                {"index": i, "price": bars[i].low, "ts": bars[i].timestamp.isoformat()}
            )

    labels: list[str] = []
    if len(swing_highs) >= 2:
        labels.append("HH" if swing_highs[-1]["price"] > swing_highs[-2]["price"] else "LH")
    if len(swing_lows) >= 2:
        labels.append("HL" if swing_lows[-1]["price"] > swing_lows[-2]["price"] else "LL")

    last_close = bars[-1].close
    bos: str | None = None
    choch: str | None = None
    if swing_highs and last_close > swing_highs[-1]["price"]:
        bos = "bullish_bos"
        if "LH" in labels and "LL" in labels:
            choch = "bullish_choch"
    elif swing_lows and last_close < swing_lows[-1]["price"]:
        bos = "bearish_bos"
        if "HH" in labels and "HL" in labels:
            choch = "bearish_choch"

    if labels == ["HH", "HL"]:
        trend = "bullish"
    elif labels == ["LH", "LL"]:
        trend = "bearish"
    else:
        trend = "mixed_or_ranging"

    support_levels = sorted({round(s["price"], 6) for s in swing_lows[-4:]})
    resistance_levels = sorted({round(s["price"], 6) for s in swing_highs[-4:]})

    return {
        "trend_structure": trend,
        "structure_labels": labels,
        "swing_highs": swing_highs[-5:],
        "swing_lows": swing_lows[-5:],
        "break_of_structure": bos,
        "change_of_character": choch,
        "support_levels": support_levels,
        "resistance_levels": resistance_levels,
    }


def _compute_indicators_summary(bars: list[OHLCVRow], volume_available: bool) -> dict[str, Any]:
    closes = [b.close for b in bars]
    sma20 = calc_sma(closes, 20)[-1]
    sma50 = calc_sma(closes, 50)[-1]
    sma200 = calc_sma(closes, 200)[-1]
    ema9 = calc_ema(closes, 9)[-1]
    ema20 = calc_ema(closes, 20)[-1]
    ema50 = calc_ema(closes, 50)[-1]
    ema200 = calc_ema(closes, 200)[-1]
    rsi14 = calc_rsi(closes, 14)[-1]
    macd_res = calc_macd(closes)
    atr14 = calc_atr(bars, 14)[-1]
    adx_res = calc_adx(bars, 14)
    bb_res = calc_bollinger(closes, 20, 2.0)

    last_close = closes[-1]
    atr_pct = (atr14 / last_close * 100.0) if atr14 is not None and last_close > 0 else None

    vols = [b.volume for b in bars]
    avg_vol_20 = sum(vols[-20:]) / min(len(vols), 20)
    rel_vol = (vols[-1] / avg_vol_20) if volume_available and avg_vol_20 > 0 else None

    # Regime / Momentum / Volatility classification
    adx_val = adx_res["adx"][-1]
    bb_bw = bb_res["bandwidth"][-1]
    if atr_pct is not None and atr_pct >= 3.5:
        volatility_state = "high"
    elif atr_pct is not None and atr_pct <= 0.6:
        volatility_state = "low"
    else:
        volatility_state = "normal"

    if ema20 is not None and ema50 is not None:
        if last_close > ema20 > ema50 and (adx_val is None or adx_val >= 20.0):
            regime = "trending_bullish"
        elif last_close < ema20 < ema50 and (adx_val is None or adx_val >= 20.0):
            regime = "trending_bearish"
        elif volatility_state == "high":
            regime = "high_volatility"
        else:
            regime = "sideways"
    elif ema20 is not None:
        regime = "trending_bullish" if last_close > ema20 else "trending_bearish"
    else:
        regime = "uncertain"

    macd_hist = macd_res["histogram"][-1]
    if rsi14 is not None and macd_hist is not None:
        if rsi14 > 55 and macd_hist > 0:
            momentum_state = "bullish"
        elif rsi14 < 45 and macd_hist < 0:
            momentum_state = "bearish"
        else:
            momentum_state = "neutral"
    else:
        momentum_state = "insufficient_data"

    return {
        "latest_close": last_close,
        "sma_20": sma20,
        "sma_50": sma50,
        "sma_200": sma200,
        "ema_9": ema9,
        "ema_20": ema20,
        "ema_50": ema50,
        "ema_200": ema200,
        "rsi_14": rsi14,
        "macd": macd_res["macd"][-1],
        "macd_signal": macd_res["signal"][-1],
        "macd_histogram": macd_hist,
        "atr_14": atr14,
        "atr_pct": atr_pct,
        "adx_14": adx_val,
        "plus_di_14": adx_res["plus_di"][-1],
        "minus_di_14": adx_res["minus_di"][-1],
        "bb_upper": bb_res["upper"][-1],
        "bb_middle": bb_res["middle"][-1],
        "bb_lower": bb_res["lower"][-1],
        "bb_bandwidth": bb_bw,
        "volume_latest": vols[-1] if volume_available else None,
        "volume_sma_20": avg_vol_20 if volume_available else None,
        "relative_volume": rel_vol,
        "market_regime": regime,
        "momentum_state": momentum_state,
        "volatility_state": volatility_state,
    }


# ---------------------------------------------------------------------------
# Strategy Evaluation & Signal Generation
# ---------------------------------------------------------------------------


def evaluate_strategies(
    ind: dict[str, Any],
    struct: dict[str, Any],
    *,
    asset_class: str,
    volume_available: bool,
) -> list[dict[str, Any]]:
    """Evaluate the 6 TradeMind strategy families using validated metrics."""
    close = ind["latest_close"]
    ema9 = ind["ema_9"]
    ema20 = ind["ema_20"]
    ema50 = ind["ema_50"]
    rsi = ind["rsi_14"]
    macd_hist = ind["macd_histogram"]
    adx = ind["adx_14"]
    bb_up = ind["bb_upper"]
    bb_lo = ind["bb_lower"]
    rel_vol = ind["relative_volume"]
    regime = ind["market_regime"]
    trend = struct["trend_structure"]
    bos = struct["break_of_structure"]

    results: list[dict[str, Any]] = []

    def _build(
        name: str,
        direction: str,
        satisfied: list[str],
        not_satisfied: list[str],
        rejections: list[str],
    ) -> dict[str, Any]:
        total = len(satisfied) + len(not_satisfied)
        score = round(len(satisfied) / total, 3) if total > 0 else 0.0
        eligible = direction in {"BUY", "SELL"} and not not_satisfied and not rejections
        return {
            "strategy_name": name,
            "direction": direction if eligible else "NO_TRADE",
            "conditions_satisfied": satisfied,
            "conditions_not_satisfied": not_satisfied,
            "confirmation_status": "confirmed" if eligible else "not_confirmed",
            "score": score,
            "eligible": eligible,
            "rejection_reasons": rejections,
        }

    # 1. Trend Following
    sat, nsat, rej = [], [], []
    if regime in {"trending_bullish", "trending_bearish"}:
        sat.append(f"Regime is {regime}")
    else:
        nsat.append(f"Regime '{regime}' is not trending")
    if ema20 is not None and ema50 is not None:
        if close > ema20 > ema50:
            sat.append("Price > EMA20 > EMA50")
            tf_dir = "BUY"
        elif close < ema20 < ema50:
            sat.append("Price < EMA20 < EMA50")
            tf_dir = "SELL"
        else:
            nsat.append("EMA20/EMA50 alignment incomplete")
            tf_dir = "NO_TRADE"
    else:
        nsat.append("EMA50 unavailable (insufficient history)")
        tf_dir = "NO_TRADE"
    if adx is not None and adx >= 20.0:
        sat.append(f"ADX={adx:.1f} >= 20")
    elif adx is not None:
        nsat.append(f"ADX={adx:.1f} < 20 (weak trend)")
    if macd_hist is not None and (
        (tf_dir == "BUY" and macd_hist > 0) or (tf_dir == "SELL" and macd_hist < 0)
    ):
        sat.append("MACD histogram aligns with trend")
    else:
        nsat.append("MACD histogram lacks directional alignment")
    if nsat:
        rej.extend(nsat)
    results.append(_build("trend_following", tf_dir, sat, nsat, rej))

    # 2. Pullback Trading
    sat, nsat, rej = [], [], []
    pb_dir = "NO_TRADE"
    if trend == "bullish" and ema20 is not None and ema50 is not None and ema20 > ema50:
        sat.append("Bullish structure with EMA20 > EMA50")
        if rsi is not None and 38.0 <= rsi <= 55.0 and abs(close - ema20) / close <= 0.015:
            sat.append(f"Pullback near EMA20 with RSI={rsi:.1f} in [38, 55]")
            pb_dir = "BUY"
        else:
            nsat.append("Price/RSI not in bullish pullback zone")
    elif trend == "bearish" and ema20 is not None and ema50 is not None and ema20 < ema50:
        sat.append("Bearish structure with EMA20 < EMA50")
        if rsi is not None and 45.0 <= rsi <= 62.0 and abs(close - ema20) / close <= 0.015:
            sat.append(f"Pullback near EMA20 with RSI={rsi:.1f} in [45, 62]")
            pb_dir = "SELL"
        else:
            nsat.append("Price/RSI not in bearish pullback zone")
    else:
        nsat.append("Clear trend structure + EMA20/50 trend missing")
    if nsat:
        rej.extend(nsat)
    results.append(_build("pullback_trading", pb_dir, sat, nsat, rej))

    # 3. Range Trading
    sat, nsat, rej = [], [], []
    rng_dir = "NO_TRADE"
    if regime == "sideways":
        sat.append("Market regime is sideways")
    else:
        nsat.append(f"Regime '{regime}' is not sideways")
    if rsi is not None and bb_lo is not None and bb_up is not None:
        if close <= bb_lo * 1.005 and rsi <= 35.0:
            sat.append(f"Price near lower BB and RSI={rsi:.1f} <= 35")
            rng_dir = "BUY"
        elif close >= bb_up * 0.995 and rsi >= 65.0:
            sat.append(f"Price near upper BB and RSI={rsi:.1f} >= 65")
            rng_dir = "SELL"
        else:
            nsat.append("Price/RSI not at range extreme")
    else:
        nsat.append("Bollinger/RSI unavailable")
    if nsat:
        rej.extend(nsat)
    results.append(_build("range_trading", rng_dir, sat, nsat, rej))

    # 4. Volatility Breakout
    sat, nsat, rej = [], [], []
    vb_dir = "NO_TRADE"
    if not volume_available:
        nsat.append(f"Reliable volume unavailable for {asset_class}")
    elif rel_vol is not None and rel_vol >= 1.3:
        sat.append(f"Relative volume={rel_vol:.2f}x >= 1.3x")
    else:
        nsat.append("Relative volume < 1.3x breakout threshold")
    if bos == "bullish_bos" and bb_up is not None and close > bb_up:
        sat.append("Bullish BOS above upper Bollinger Band")
        vb_dir = "BUY"
    elif bos == "bearish_bos" and bb_lo is not None and close < bb_lo:
        sat.append("Bearish BOS below lower Bollinger Band")
        vb_dir = "SELL"
    else:
        nsat.append("No confirmed BOS outside Bollinger Band")
    if nsat:
        rej.extend(nsat)
    results.append(_build("volatility_breakout", vb_dir, sat, nsat, rej))

    # 5. Momentum Continuation
    sat, nsat, rej = [], [], []
    mc_dir = "NO_TRADE"
    if not volume_available:
        nsat.append(f"Reliable volume unavailable for {asset_class}")
    elif rel_vol is not None and rel_vol >= 1.1:
        sat.append(f"Relative volume={rel_vol:.2f}x >= 1.1x")
    else:
        nsat.append("Insufficient volume confirmation (< 1.1x)")
    if ema9 is not None and ema20 is not None and rsi is not None and macd_hist is not None:
        if close > ema9 > ema20 and 55.0 <= rsi <= 72.0 and macd_hist > 0:
            sat.append("Bullish EMA9/20 stack + RSI [55,72] + MACD>0")
            mc_dir = "BUY"
        elif close < ema9 < ema20 and 28.0 <= rsi <= 45.0 and macd_hist < 0:
            sat.append("Bearish EMA9/20 stack + RSI [28,45] + MACD<0")
            mc_dir = "SELL"
        else:
            nsat.append("Momentum continuation alignment unmet")
    else:
        nsat.append("EMA/RSI/MACD unavailable")
    if nsat:
        rej.extend(nsat)
    results.append(_build("momentum_continuation", mc_dir, sat, nsat, rej))

    # 6. Mean Reversion
    sat, nsat, rej = [], [], []
    mr_dir = "NO_TRADE"
    if adx is not None and adx < 25.0:
        sat.append(f"ADX={adx:.1f} < 25 (non-trending)")
    else:
        nsat.append("ADX >= 25 or unavailable (trend risk)")
    if rsi is not None and bb_lo is not None and bb_up is not None:
        if rsi < 30.0 and close < bb_lo:
            sat.append(f"Oversold RSI={rsi:.1f} < 30 below lower BB")
            mr_dir = "BUY"
        elif rsi > 70.0 and close > bb_up:
            sat.append(f"Overbought RSI={rsi:.1f} > 70 above upper BB")
            mr_dir = "SELL"
        else:
            nsat.append("No oversold/overbought BB extreme")
    else:
        nsat.append("RSI/Bollinger unavailable")
    if nsat:
        rej.extend(nsat)
    results.append(_build("mean_reversion", mr_dir, sat, nsat, rej))

    return sorted(results, key=lambda r: (r["eligible"], r["score"]), reverse=True)


def _valid_pos_number(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) and f > 0 else None


def _floor_to_step(qty: float, step: float, precision: int) -> float:
    steps = math.floor((qty + 1e-12) / step)
    return round(steps * step, precision)


def generate_signal_and_risk(
    *,
    ind: dict[str, Any],
    struct: dict[str, Any],
    strategies: list[dict[str, Any]],
    asset_class: str,
    account_equity: float | None,
    risk_pct: float,
    market_context: dict[str, Any] | None = None,
    instrument_meta: dict[str, Any] | None = None,
    min_risk_reward: float = MIN_RISK_REWARD,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build BUY / SELL / NO_TRADE signal and explicit risk analysis."""
    eligible = [s for s in strategies if s["eligible"]]
    directions = {s["direction"] for s in eligible}

    if not eligible:
        return (
            {
                "direction": "NO_TRADE",
                "selected_strategy": None,
                "entry_price": None,
                "stop_loss": None,
                "take_profit_1": None,
                "take_profit_2": None,
                "take_profit_3": None,
                "risk_reward_ratio": None,
                "confidence_score": 0.0,
                "invalidation_conditions": [],
                "supporting_indicators": [],
                "explanation": "No strategy satisfied all entry and confirmation conditions.",
            },
            {
                "risk_per_trade_pct": risk_pct,
                "account_equity": account_equity,
                "risk_amount": None,
                "stop_distance": None,
                "stop_distance_pct": None,
                "risk_reward_ratio": None,
                "position_size_units": None,
                "position_size_unit_label": "units",
                "stop_distance_pips": None,
                "missing_metadata": [],
                "valid_stop_loss": None,
                "warnings": ["No actionable signal generated (NO_TRADE)."],
            },
        )

    if len(directions) > 1:
        return (
            {
                "direction": "NO_TRADE",
                "selected_strategy": None,
                "entry_price": None,
                "stop_loss": None,
                "take_profit_1": None,
                "take_profit_2": None,
                "take_profit_3": None,
                "risk_reward_ratio": None,
                "confidence_score": 0.0,
                "invalidation_conditions": [],
                "supporting_indicators": [],
                "explanation": "Conflicting eligible strategies produced both BUY and SELL.",
            },
            {
                "risk_per_trade_pct": risk_pct,
                "account_equity": account_equity,
                "risk_amount": None,
                "stop_distance": None,
                "stop_distance_pct": None,
                "risk_reward_ratio": None,
                "position_size_units": None,
                "position_size_unit_label": "units",
                "stop_distance_pips": None,
                "missing_metadata": [],
                "valid_stop_loss": None,
                "warnings": ["Signal rejected due to conflicting directional strategies."],
            },
        )

    best = eligible[0]
    direction = best["direction"]
    entry = float(ind["latest_close"])
    atr = ind["atr_14"]
    if atr is None or atr <= 0:
        return (
            {
                "direction": "NO_TRADE",
                "selected_strategy": best["strategy_name"],
                "entry_price": None,
                "stop_loss": None,
                "take_profit_1": None,
                "take_profit_2": None,
                "take_profit_3": None,
                "risk_reward_ratio": None,
                "confidence_score": 0.0,
                "invalidation_conditions": [],
                "supporting_indicators": [],
                "explanation": "ATR-14 unavailable; cannot compute objective stop distance.",
            },
            {
                "risk_per_trade_pct": risk_pct,
                "account_equity": account_equity,
                "risk_amount": None,
                "stop_distance": None,
                "stop_distance_pct": None,
                "risk_reward_ratio": None,
                "position_size_units": None,
                "valid_stop_loss": False,
                "warnings": ["ATR-14 unavailable; stop-loss cannot be sized objectively."],
            },
        )

    risk_dist = 1.5 * float(atr)
    if not (math.isfinite(entry) and math.isfinite(risk_dist) and entry > 0 and risk_dist > 0):
        return (
            {
                "direction": "NO_TRADE",
                "selected_strategy": best["strategy_name"],
                "entry_price": None,
                "stop_loss": None,
                "take_profit_1": None,
                "take_profit_2": None,
                "take_profit_3": None,
                "risk_reward_ratio": None,
                "confidence_score": 0.0,
                "invalidation_conditions": [],
                "supporting_indicators": [],
                "explanation": "Non-finite or non-positive entry/ATR distance; signal rejected.",
            },
            {
                "risk_per_trade_pct": risk_pct,
                "account_equity": account_equity,
                "risk_amount": None,
                "stop_distance": None,
                "stop_distance_pct": None,
                "risk_reward_ratio": None,
                "position_size_units": None,
                "valid_stop_loss": False,
                "warnings": ["Non-finite or non-positive entry/ATR distance."],
            },
        )

    if direction == "BUY":
        stop_loss = entry - risk_dist
        tp1 = entry + 1.5 * risk_dist
        tp2 = entry + 2.5 * risk_dist
        tp3 = entry + 3.5 * risk_dist
        levels_ok = (
            all(math.isfinite(x) and x > 0 for x in (stop_loss, tp1, tp2, tp3))
            and stop_loss < entry < tp1 < tp2 < tp3
        )
    else:
        stop_loss = entry + risk_dist
        tp1 = entry - 1.5 * risk_dist
        tp2 = entry - 2.5 * risk_dist
        tp3 = entry - 3.5 * risk_dist
        levels_ok = (
            all(math.isfinite(x) and x > 0 for x in (stop_loss, tp1, tp2, tp3))
            and stop_loss > entry > tp1 > tp2 > tp3 > 0
        )

    rr = (
        (abs(tp1 - entry) / abs(entry - stop_loss))
        if (levels_ok and abs(entry - stop_loss) > 0)
        else 0.0
    )
    if not levels_ok or rr + 1e-9 < min_risk_reward:
        return (
            {
                "direction": "NO_TRADE",
                "selected_strategy": best["strategy_name"],
                "entry_price": None,
                "stop_loss": None,
                "take_profit_1": None,
                "take_profit_2": None,
                "take_profit_3": None,
                "risk_reward_ratio": round(rr, 3) if math.isfinite(rr) else None,
                "confidence_score": 0.0,
                "invalidation_conditions": [],
                "supporting_indicators": [],
                "explanation": (
                    f"Non-physical/invalid trade levels or R:R ({rr:.2f}) below {min_risk_reward}."
                ),
            },
            {
                "risk_per_trade_pct": risk_pct,
                "account_equity": account_equity,
                "risk_amount": None,
                "stop_distance": round(risk_dist, 6) if math.isfinite(risk_dist) else None,
                "stop_distance_pct": round(risk_dist / entry * 100.0, 4),
                "risk_reward_ratio": round(rr, 3) if math.isfinite(rr) else None,
                "position_size_units": None,
                "valid_stop_loss": levels_ok,
                "warnings": ["Stop-loss, positive target, or minimum R:R validation failed."],
            },
        )

    meta = dict(instrument_meta or {})
    ctx = dict(market_context or {})
    risk_warnings: list[str] = []
    missing_metadata: list[str] = []
    invalid_metadata: list[str] = []

    raw_prec = meta.get("price_precision", ctx.get("price_precision", 6))
    if isinstance(raw_prec, int) and not isinstance(raw_prec, bool) and 0 <= raw_prec <= 8:
        precision = raw_prec
    else:
        if "price_precision" in meta:
            invalid_metadata.append("price_precision")
            risk_warnings.append("Invalid price_precision metadata ignored; using default 6.")
        precision = 6

    raw_qprec = meta.get("quantity_precision")
    if raw_qprec is None:
        qty_precision = 6 if asset_class == "crypto" else 4
    elif isinstance(raw_qprec, int) and not isinstance(raw_qprec, bool) and 0 <= raw_qprec <= 8:
        qty_precision = raw_qprec
    else:
        invalid_metadata.append("quantity_precision")
        risk_warnings.append("Invalid quantity_precision metadata; position sizing omitted.")
        qty_precision = -1

    qty_step: float | None = None
    if "quantity_step" in meta and meta["quantity_step"] is not None:
        qty_step = _valid_pos_number(meta["quantity_step"])
        if qty_step is None:
            invalid_metadata.append("quantity_step")
            risk_warnings.append("Invalid quantity_step (must be > 0); broker quantity omitted.")

    account_currency = str(meta.get("account_currency", "USD")).strip().upper() or "USD"
    quote_currency = meta.get("quote_currency")
    if isinstance(quote_currency, str):
        quote_currency = quote_currency.strip().upper() or None
    else:
        quote_currency = None

    risk_amount: float | None = None
    pos_size: float | None = None
    theoretical_pos_size: float | None = None
    broker_order_qty: float | None = None
    pos_unit_label = "units"
    stop_pips: float | None = None

    raw_pip_size = meta.get("pip_size", ctx.get("pip_size"))
    pip_size = _valid_pos_number(raw_pip_size)
    if "pip_size" in meta and meta["pip_size"] is not None and pip_size is None:
        invalid_metadata.append("pip_size")
        risk_warnings.append("Invalid pip_size (must be > 0).")
    if asset_class == "forex" and pip_size is not None:
        stop_pips = round(risk_dist / pip_size, 2)

    valid_equity = _valid_pos_number(account_equity)
    valid_risk = _valid_pos_number(risk_pct)
    if (
        valid_equity is not None
        and valid_risk is not None
        and valid_risk <= 5.0
        and qty_precision >= 0
    ):
        risk_amount = round(valid_equity * (valid_risk / 100.0), 4)
        fx_rate = _valid_pos_number(meta.get("quote_to_account_rate"))
        if (
            "quote_to_account_rate" in meta
            and meta["quote_to_account_rate"] is not None
            and fx_rate is None
        ):
            invalid_metadata.append("quote_to_account_rate")
            risk_warnings.append("Invalid quote_to_account_rate (must be > 0).")

        needs_fx_conv = (
            quote_currency is not None
            and quote_currency != account_currency
            and asset_class != "forex"
            and fx_rate is None
        )
        conv = fx_rate if fx_rate is not None else 1.0

        if asset_class == "crypto":
            if needs_fx_conv:
                missing_metadata.append("quote_to_account_rate")
                risk_warnings.append(
                    f"Position size omitted: quote currency '{quote_currency}' != "
                    f"account_currency '{account_currency}' without quote_to_account_rate."
                )
            else:
                theoretical_pos_size = round(risk_amount / (risk_dist * conv), qty_precision)
                pos_unit_label = "base_units"
        elif asset_class == "equity":
            if needs_fx_conv:
                missing_metadata.append("quote_to_account_rate")
                risk_warnings.append(
                    f"Position size omitted: quote currency '{quote_currency}' != "
                    f"account_currency '{account_currency}' without quote_to_account_rate."
                )
            else:
                theoretical_pos_size = round(risk_amount / (risk_dist * conv), qty_precision)
                pos_unit_label = "shares"
        elif asset_class == "forex":
            raw_pv = meta.get("pip_value_per_lot", ctx.get("pip_value_per_lot"))
            pip_val = _valid_pos_number(raw_pv)
            if (
                "pip_value_per_lot" in meta
                and meta["pip_value_per_lot"] is not None
                and pip_val is None
            ):
                invalid_metadata.append("pip_value_per_lot")
                risk_warnings.append("Invalid pip_value_per_lot (must be > 0); sizing omitted.")
            elif pip_val is not None and stop_pips is not None and stop_pips > 0:
                theoretical_pos_size = round(risk_amount / (stop_pips * pip_val), qty_precision)
                pos_unit_label = "lots"
            else:
                missing_metadata.append("pip_value_per_lot")
                risk_warnings.append(
                    "Position size omitted for 'forex': pip_value_per_lot metadata "
                    "not provided (never invented)."
                )
        else:
            raw_mult = meta.get("contract_multiplier", meta.get("point_value"))
            mult = _valid_pos_number(raw_mult)
            raw_ts = meta.get("tick_size")
            raw_tv = meta.get("tick_value")
            tick_size = _valid_pos_number(raw_ts)
            tick_value = _valid_pos_number(raw_tv)
            if (
                (
                    "contract_multiplier" in meta
                    and meta["contract_multiplier"] is not None
                    and mult is None
                )
                or ("point_value" in meta and meta["point_value"] is not None and mult is None)
                or ("tick_size" in meta and meta["tick_size"] is not None and tick_size is None)
                or ("tick_value" in meta and meta["tick_value"] is not None and tick_value is None)
            ):
                invalid_metadata.append("contract_or_tick_spec")
                risk_warnings.append(
                    f"Invalid contract_multiplier or tick_size/tick_value for "
                    f"'{asset_class}'; sizing omitted."
                )
            elif mult is not None:
                if needs_fx_conv:
                    missing_metadata.append("quote_to_account_rate")
                    risk_warnings.append(
                        f"Position size omitted: quote currency '{quote_currency}' != "
                        f"account_currency '{account_currency}' without quote_to_account_rate."
                    )
                else:
                    theoretical_pos_size = round(
                        risk_amount / (risk_dist * mult * conv), qty_precision
                    )
                    pos_unit_label = "contracts"
            elif tick_size is not None and tick_value is not None:
                risk_per_contract = (risk_dist / tick_size) * tick_value * conv
                theoretical_pos_size = round(risk_amount / risk_per_contract, qty_precision)
                pos_unit_label = "contracts"
            else:
                missing_metadata.append("contract_multiplier")
                risk_warnings.append(
                    f"Position size omitted for '{asset_class}': contract_multiplier / point_value "
                    "metadata not provided (never invented)."
                )

        if theoretical_pos_size is not None:
            if qty_step is not None:
                broker_order_qty = _floor_to_step(theoretical_pos_size, qty_step, qty_precision)
                pos_size = broker_order_qty if broker_order_qty > 0 else None
                if pos_size is None:
                    risk_warnings.append(
                        "Theoretical position size is smaller than minimum quantity_step."
                    )
            else:
                pos_size = theoretical_pos_size
                risk_warnings.append(
                    "quantity_step not provided: position_size_units reflects theoretical size, "
                    "not a broker-rounded order quantity."
                )
    else:
        if account_equity is not None and valid_equity is None:
            invalid_metadata.append("account_equity")
        if valid_risk is None or valid_risk > 5.0:
            invalid_metadata.append("risk_pct")
        if account_equity is None:
            missing_metadata.append("account_equity")
        risk_warnings.append(
            "Position size omitted: provide valid --equity (>0) and "
            "--risk-pct (0-5) to compute sizing."
        )

    signal = {
        "direction": direction,
        "selected_strategy": best["strategy_name"],
        "entry_price": round(entry, precision),
        "stop_loss": round(stop_loss, precision),
        "take_profit_1": round(tp1, precision),
        "take_profit_2": round(tp2, precision),
        "take_profit_3": round(tp3, precision),
        "risk_reward_ratio": round(rr, 3),
        "confidence_score": best["score"],
        "invalidation_conditions": [
            f"Close beyond stop-loss {round(stop_loss, precision)}",
            f"Structure flip against {direction} ({struct['trend_structure']})",
        ],
        "supporting_indicators": best["conditions_satisfied"],
        "explanation": (
            f"{best['strategy_name']} triggered {direction} with evidence alignment "
            f"score {best['score']:.2f} in {ind['market_regime']} regime."
        ),
    }
    risk = {
        "risk_per_trade_pct": risk_pct,
        "account_equity": account_equity,
        "account_currency": account_currency,
        "risk_amount": risk_amount,
        "stop_distance": round(risk_dist, precision),
        "stop_distance_pips": stop_pips,
        "stop_distance_pct": round(risk_dist / entry * 100.0, 4),
        "risk_reward_ratio": round(rr, 3),
        "theoretical_position_size": theoretical_pos_size,
        "broker_order_quantity": broker_order_qty,
        "position_size_units": pos_size,
        "position_size_unit_label": pos_unit_label,
        "missing_metadata": missing_metadata,
        "invalid_metadata": invalid_metadata,
        "valid_stop_loss": levels_ok,
        "warnings": risk_warnings,
    }
    return signal, risk


def _format_readable_report(payload: dict[str, Any]) -> str:
    mkt = payload["market_information"]
    dq = payload["data_quality"]
    sig = payload["signal"]
    risk = payload["risk_analysis"]
    lines = [
        (
            f"# TradeMind Standalone Quantitative Report — {mkt['symbol']} "
            f"({mkt['market']}, {mkt['timeframe']})"
        ),
        f"- **Decision**: `{sig['direction']}`"
        + (f" via `{sig['selected_strategy']}`" if sig["selected_strategy"] else ""),
        (
            f"- **Data Quality**: valid=`{dq['valid']}`, bars=`{dq['valid_bars']}`, "
            f"format=`{dq['input_format']}`"
        ),
        f"- **Range**: `{dq['start_timestamp']}` -> `{dq['end_timestamp']}`",
    ]
    if sig["direction"] in {"BUY", "SELL"}:
        lines.extend(
            [
                f"- **Entry**: `{sig['entry_price']}` | **Stop Loss**: `{sig['stop_loss']}`",
                (
                    f"- **Targets**: TP1=`{sig['take_profit_1']}`, "
                    f"TP2=`{sig['take_profit_2']}`, TP3=`{sig['take_profit_3']}`"
                ),
                (
                    f"- **R:R**: `{sig['risk_reward_ratio']}` | "
                    f"**Alignment Score**: `{sig['confidence_score']}`"
                ),
                f"- **Stop Distance**: `{risk['stop_distance']}` ({risk['stop_distance_pct']}%)",
            ]
        )
        if risk["position_size_units"] is not None:
            lines.append(
                f"- **Position Size**: `{risk['position_size_units']}` units "
                f"(risk `{risk['risk_amount']}`)"
            )
    else:
        lines.append(f"- **Reason**: {sig['explanation']}")

    if payload["warnings"]:
        lines.append("- **Warnings**: " + "; ".join(payload["warnings"]))
    lines.append("- **Limitations**: " + "; ".join(payload["analysis_limitations"]))
    return "\n".join(lines)


def analyze_file(
    file_path: Path,
    *,
    symbol: str = "UNKNOWN",
    asset_class: str = "crypto",
    timeframe: str = "1h",
    account_equity: float | None = None,
    risk_pct: float = 1.0,
    instrument_meta: dict[str, Any] | None = None,
    confirm_latest_closed: bool | None = None,
    exclude_unverified_latest: bool = False,
    exclude_incomplete: bool = True,
    min_risk_reward: float = MIN_RISK_REWARD,
) -> dict[str, Any]:
    """Run complete standalone quantitative analysis on an OHLCV CSV or JSON file."""
    suggestion = suggest_market_from_symbol(symbol)
    if asset_class.strip().lower() == "auto":
        if suggestion["suggested_market"] is None or suggestion["ambiguous"]:
            raise ValueError(
                f"Market for symbol '{symbol}' is ambiguous ({suggestion['note']}); "
                f"specify --market explicitly from {sorted(SUPPORTED_MARKETS)}."
            )
        asset_norm = str(suggestion["suggested_market"])
    else:
        asset_norm = normalize_market_name(asset_class)

    market_ctx = get_market_context(asset_norm, symbol, instrument_meta)
    bars, quality = load_and_validate_ohlcv(
        file_path,
        timeframe=timeframe,
        asset_class=asset_norm,
        confirm_latest_closed=confirm_latest_closed,
        exclude_unverified_latest=exclude_unverified_latest,
        exclude_incomplete=exclude_incomplete,
    )
    limitations = [
        (
            "Offline uploaded-dataset analysis only; live market quotes, news, "
            "and economic calendar events were not checked."
        ),
        (
            "Confidence/alignment score reflects multi-factor indicator alignment, "
            "not calibrated historical win probability."
        ),
    ]
    limitations.extend(market_ctx.get("notes", []))

    if not quality.valid:
        payload: dict[str, Any] = {
            "market_information": {
                "symbol": symbol,
                "market": asset_norm,
                "timeframe": timeframe,
                "data_source": "uploaded_ohlcv_dataset",
                "symbol_suggestion": suggestion,
                "market_context": market_ctx,
            },
            "data_quality": asdict(quality),
            "indicators": {},
            "market_structure": {},
            "strategy_results": [],
            "signal": {
                "direction": "NO_TRADE",
                "selected_strategy": None,
                "entry_price": None,
                "stop_loss": None,
                "take_profit_1": None,
                "take_profit_2": None,
                "take_profit_3": None,
                "risk_reward_ratio": None,
                "confidence_score": 0.0,
                "invalidation_conditions": [],
                "supporting_indicators": [],
                "explanation": "Data validation failed; see data_quality.errors.",
            },
            "risk_analysis": {
                "risk_per_trade_pct": risk_pct,
                "account_equity": account_equity,
                "risk_amount": None,
                "stop_distance": None,
                "stop_distance_pct": None,
                "risk_reward_ratio": None,
                "position_size_units": None,
                "position_size_unit_label": "units",
                "stop_distance_pips": None,
                "missing_metadata": [],
                "valid_stop_loss": None,
                "warnings": ["Risk analysis skipped due to invalid/insufficient dataset."],
            },
            "warnings": list(quality.warnings),
            "analysis_limitations": limitations,
        }
        payload["readable_report"] = _format_readable_report(payload)
        return payload

    ind = _compute_indicators_summary(bars, quality.volume_available)
    struct = analyze_structure(bars)
    strategies = evaluate_strategies(
        ind, struct, asset_class=asset_norm, volume_available=quality.volume_available
    )
    signal, risk = generate_signal_and_risk(
        ind=ind,
        struct=struct,
        strategies=strategies,
        asset_class=asset_norm,
        account_equity=account_equity,
        risk_pct=risk_pct,
        market_context=market_ctx,
        instrument_meta=instrument_meta,
        min_risk_reward=min_risk_reward,
    )
    signal["candle_confirmation_status"] = (
        "confirmed_closed_candles"
        if quality.latest_candle_status in {"confirmed", "confirmed_after_exclusion"}
        else "unverified_latest_candle"
    )
    all_warnings = list(dict.fromkeys([*quality.warnings, *risk["warnings"]]))
    payload = {
        "market_information": {
            "symbol": symbol,
            "market": asset_norm,
            "timeframe": timeframe,
            "data_source": "uploaded_ohlcv_dataset",
            "symbol_suggestion": suggestion,
            "market_context": market_ctx,
        },
        "data_quality": asdict(quality),
        "indicators": ind,
        "market_structure": struct,
        "strategy_results": strategies,
        "signal": signal,
        "risk_analysis": risk,
        "warnings": all_warnings,
        "analysis_limitations": limitations,
    }
    payload["readable_report"] = _format_readable_report(payload)
    return payload


def select_analysis_mode(*, has_screenshot: bool, has_ohlcv: bool) -> str:
    """Select analysis mode automatically from provided user inputs."""
    if has_screenshot and has_ohlcv:
        return "combined_analysis"
    if has_ohlcv:
        return "quantitative_analysis"
    if has_screenshot:
        return "visual_analysis"
    return "insufficient_inputs"


def _norm_bias(raw: Any) -> str:
    text = str(raw or "").strip().lower()
    if text in {"buy", "long", "bullish", "uptrend", "up"}:
        return "bullish"
    if text in {"sell", "short", "bearish", "downtrend", "down"}:
        return "bearish"
    if text in {"no_trade", "neutral", "sideways", "ranging", "mixed", "mixed_or_ranging"}:
        return "neutral"
    return "unknown"


_AMBIGUOUS_CONTEXT_TOKENS = frozenset(
    {
        "UNKNOWN",
        "N/A",
        "NA",
        "NONE",
        "NULL",
        "UNSPECIFIED",
        "MISSING",
        "AMBIGUOUS",
        "UNCLEAR",
        "TBD",
        "MULTIPLE",
        "VARIOUS",
        "ANY",
        "ALL",
    }
)


def _has_ambiguous_context_markers(raw_text: str) -> bool:
    """Return True when raw context contains multi-value or uncertainty markers."""
    lower = raw_text.lower()
    if any(ch in raw_text for ch in (",", "|", ";", "?", "*", "~", "&")):
        return True
    return bool(re.search(r"\b(or|vs)\b", lower))


def _normalize_symbol_for_compare(raw: Any) -> str | None:
    """Normalize unambiguous symbol formats (e.g. BTC/USDT, BINANCE:BTC-USDT)."""
    if raw is None:
        return None
    raw_str = str(raw).strip()
    if not raw_str or _has_ambiguous_context_markers(raw_str):
        return None
    text = raw_str.upper()
    if ":" in text:
        parts = text.split(":", 1)
        text = parts[1].strip()
        if ":" in text:
            return None
    for ch in ("/", "-", "_", " "):
        text = text.replace(ch, "")
    if not text or text in _AMBIGUOUS_CONTEXT_TOKENS or not text.isalnum() or len(text) < 2:
        return None
    return text


_TF_COMPARE_ALIASES: dict[str, str] = {
    "1m": "1m",
    "1min": "1m",
    "5m": "5m",
    "5min": "5m",
    "15m": "15m",
    "15min": "15m",
    "30m": "30m",
    "30min": "30m",
    "1h": "1h",
    "60m": "1h",
    "1hr": "1h",
    "1hour": "1h",
    "4h": "4h",
    "240m": "4h",
    "4hr": "4h",
    "4hour": "4h",
    "1d": "1d",
    "d": "1d",
    "1day": "1d",
    "daily": "1d",
    "1w": "1w",
    "w": "1w",
    "1week": "1w",
    "weekly": "1w",
}


def _normalize_timeframe_for_compare(raw: Any) -> str | None:
    """Normalize unambiguous timeframe strings (e.g. 1H, 60m, 1D) for comparison."""
    if raw is None:
        return None
    raw_str = str(raw).strip()
    if not raw_str or _has_ambiguous_context_markers(raw_str):
        return None
    if "/" in raw_str:
        return None
    text = raw_str.lower().replace(" ", "")
    if not text or text.upper() in _AMBIGUOUS_CONTEXT_TOKENS:
        return None
    if text in _TF_COMPARE_ALIASES:
        return _TF_COMPARE_ALIASES[text]
    m = re.fullmatch(r"([1-9]\d*)([mhdw])", text)
    if m:
        return f"{int(m.group(1))}{m.group(2)}"
    return None


def compare_visual_and_quantitative(
    visual: Any,
    quant: dict[str, Any],
) -> dict[str, Any]:
    """Compare independent visual (screenshot) and quantitative (CSV/JSON) analyses."""
    agreements: list[str] = []
    disagreements: list[str] = []
    context_warnings: list[str] = []

    q_mkt = quant.get("market_information", {})
    q_ind = quant.get("indicators", {})
    q_struct = quant.get("market_structure", {})
    q_sig = quant.get("signal", {})

    if not isinstance(visual, dict):
        return {
            "dimensions_compared": [
                "symbol",
                "timeframe",
                "trend_direction",
                "market_structure",
                "momentum",
                "support_and_resistance",
                "indicator_interpretation",
                "strategy_direction",
                "entry_areas",
                "stop_loss_logic",
                "risk_reward",
            ],
            "agreements": [],
            "disagreements": [
                "visual_observations: missing or invalid visual observations structure."
            ],
            "context_warnings": ["Visual observations missing or invalid."],
            "symbol_match_status": "missing_visual",
            "timeframe_match_status": "missing_visual",
            "symbol_mismatch": False,
            "timeframe_mismatch": False,
            "directional_conflict": False,
            "insufficient_visual_evidence": True,
            "recommended_decision": "NO_TRADE",
            "comparison_summary": (
                "Visual observations are missing or invalid; combined mode cannot "
                "confirm a directional trade and defaults to NO_TRADE."
            ),
        }

    q_sym = _normalize_symbol_for_compare(q_mkt.get("symbol"))
    v_sym = _normalize_symbol_for_compare(visual.get("symbol"))
    symbol_mismatch = False
    if v_sym is not None and q_sym is not None:
        if v_sym == q_sym:
            symbol_match_status = "matched"
            agreements.append(f"symbol: both {q_sym}")
        else:
            symbol_match_status = "mismatch"
            symbol_mismatch = True
            msg = f"symbol_mismatch: visual={v_sym} vs quantitative={q_sym}"
            disagreements.append(msg)
            context_warnings.append(msg)
    elif v_sym is None and q_sym is None:
        symbol_match_status = "missing_both"
        context_warnings.append("Both visual and quantitative symbols are missing/unknown.")
    elif v_sym is None:
        symbol_match_status = "missing_visual"
        context_warnings.append(
            f"Visual symbol missing/unknown; cannot verify screenshot matches {q_sym}."
        )
    else:
        symbol_match_status = "missing_quantitative"
        context_warnings.append(
            f"Quantitative symbol missing/unknown; cannot verify dataset matches {v_sym}."
        )

    q_tf = _normalize_timeframe_for_compare(q_mkt.get("timeframe"))
    v_tf = _normalize_timeframe_for_compare(visual.get("timeframe"))
    timeframe_mismatch = False
    if v_tf is not None and q_tf is not None:
        if v_tf == q_tf:
            timeframe_match_status = "matched"
            agreements.append(f"timeframe: both {q_tf}")
        else:
            timeframe_match_status = "mismatch"
            timeframe_mismatch = True
            msg = f"timeframe_mismatch: visual={v_tf} vs quantitative={q_tf}"
            disagreements.append(msg)
            context_warnings.append(msg)
    elif v_tf is None and q_tf is None:
        timeframe_match_status = "missing_both"
        context_warnings.append("Both visual and quantitative timeframes are missing/unknown.")
    elif v_tf is None:
        timeframe_match_status = "missing_visual"
        context_warnings.append(
            f"Visual timeframe missing/unknown; cannot verify screenshot matches {q_tf}."
        )
    else:
        timeframe_match_status = "missing_quantitative"
        context_warnings.append(
            f"Quantitative timeframe missing/unknown; cannot verify dataset matches {v_tf}."
        )

    q_trend = _norm_bias(q_ind.get("market_regime") or q_struct.get("trend_structure"))
    v_trend = _norm_bias(visual.get("trend_direction"))
    if v_trend != "unknown" and q_trend != "unknown":
        if v_trend == q_trend:
            agreements.append(f"trend_direction: both {q_trend}")
        else:
            disagreements.append(f"trend_direction: visual={v_trend} vs quantitative={q_trend}")

    q_struct_bias = _norm_bias(q_struct.get("trend_structure"))
    v_struct_bias = _norm_bias(visual.get("market_structure"))
    if v_struct_bias != "unknown" and q_struct_bias != "unknown":
        if v_struct_bias == q_struct_bias:
            agreements.append(f"market_structure: both {q_struct_bias}")
        else:
            disagreements.append(
                f"market_structure: visual={v_struct_bias} vs quantitative={q_struct_bias}"
            )

    q_mom = _norm_bias(q_ind.get("momentum_state"))
    v_mom = _norm_bias(visual.get("momentum"))
    if v_mom != "unknown" and q_mom != "unknown":
        if v_mom == q_mom:
            agreements.append(f"momentum: both {q_mom}")
        else:
            disagreements.append(f"momentum: visual={v_mom} vs quantitative={q_mom}")

    q_dir_raw = str(q_sig.get("direction", "NO_TRADE")).upper()
    v_dir_raw = str(visual.get("direction", "")).upper()
    q_dir = _norm_bias(q_dir_raw)
    v_dir = _norm_bias(v_dir_raw)
    directional_conflict = False
    no_trade_from_either = q_dir_raw == "NO_TRADE" or v_dir_raw == "NO_TRADE"

    if v_dir in {"bullish", "bearish"} and q_dir in {"bullish", "bearish"} and v_dir != q_dir:
        directional_conflict = True
        disagreements.append(
            f"strategy_direction: visual={visual.get('direction')} vs "
            f"quantitative={q_sig.get('direction')}"
        )
    elif v_dir != "unknown" and q_dir != "unknown":
        if v_dir == q_dir:
            agreements.append(f"strategy_direction: both {q_sig.get('direction')}")
        else:
            disagreements.append(
                f"strategy_direction: visual={visual.get('direction')} vs "
                f"quantitative={q_sig.get('direction')}"
            )

    # Check numeric entry / stop / R:R / S&R notes when provided
    for dim, v_key, q_val in (
        ("support_and_resistance", "support_resistance_note", q_struct.get("support_levels")),
        ("indicator_interpretation", "indicator_note", q_ind.get("rsi_14")),
        ("entry_areas", "entry_price", q_sig.get("entry_price")),
        ("stop_loss_logic", "stop_loss", q_sig.get("stop_loss")),
        ("risk_reward", "risk_reward_ratio", q_sig.get("risk_reward_ratio")),
    ):
        v_val = visual.get(v_key)
        if v_val is None or q_val is None:
            continue
        if isinstance(v_val, (int, float)) and isinstance(q_val, (int, float)) and q_val != 0:
            rel_diff = abs(float(v_val) - float(q_val)) / abs(float(q_val))
            if rel_diff > 0.05:
                disagreements.append(f"{dim}: visual={v_val} differs >5% from quantitative={q_val}")
            else:
                agreements.append(f"{dim}: visual ({v_val}) aligns within 5% of quant ({q_val})")

    unreadable = bool(visual.get("unreadable_labels", False))
    if unreadable:
        disagreements.append("chart_readability: screenshot price/indicator labels unreadable")

    has_visual_evidence = any(
        _norm_bias(visual.get(k)) != "unknown"
        for k in ("direction", "trend_direction", "market_structure", "momentum")
    )
    insufficient_visual = unreadable or not has_visual_evidence
    if not has_visual_evidence:
        disagreements.append(
            "visual_evidence: insufficient directional, structure, or momentum observations."
        )

    context_unverified = (symbol_match_status != "matched") or (timeframe_match_status != "matched")
    if (
        symbol_mismatch
        or timeframe_mismatch
        or context_unverified
        or directional_conflict
        or no_trade_from_either
        or insufficient_visual
        or len(disagreements) >= 2
    ):
        final_decision = "NO_TRADE"
        if symbol_mismatch or timeframe_mismatch:
            reason = (
                "Symbol or timeframe mismatch between visual screenshot and quantitative "
                "dataset; refusing combined trading conclusion and defaulting to NO_TRADE."
            )
        elif context_unverified:
            reason = (
                "Symbol or timeframe is missing, unknown, or ambiguous in visual or "
                "quantitative analysis; combined mode requires verified matching context "
                "and defaults to NO_TRADE."
            )
        elif directional_conflict:
            reason = (
                "Visual chart analysis and quantitative OHLCV analysis conflict on direction; "
                "defaulting to NO_TRADE and clearing actionable trade parameters."
            )
        elif no_trade_from_either:
            reason = (
                "At least one analysis returned NO_TRADE; combined mode does not override "
                "NO_TRADE into an actionable signal."
            )
        elif insufficient_visual:
            reason = (
                "Insufficient or unreadable visual chart evidence in combined mode; "
                "defaulting to NO_TRADE rather than assuming agreement."
            )
        else:
            reason = (
                "Visual chart analysis and quantitative OHLCV analysis conflict; "
                "defaulting to NO_TRADE rather than forcing agreement."
            )
    else:
        final_decision = str(q_sig.get("direction", "NO_TRADE"))
        reason = "Visual and quantitative evidence are aligned."

    return {
        "dimensions_compared": [
            "symbol",
            "timeframe",
            "trend_direction",
            "market_structure",
            "momentum",
            "support_and_resistance",
            "indicator_interpretation",
            "strategy_direction",
            "entry_areas",
            "stop_loss_logic",
            "risk_reward",
        ],
        "agreements": agreements,
        "disagreements": disagreements,
        "context_warnings": context_warnings,
        "symbol_match_status": symbol_match_status,
        "timeframe_match_status": timeframe_match_status,
        "symbol_mismatch": symbol_mismatch,
        "timeframe_mismatch": timeframe_mismatch,
        "directional_conflict": directional_conflict,
        "insufficient_visual_evidence": insufficient_visual,
        "recommended_decision": final_decision,
        "comparison_summary": reason,
    }


def format_unified_report(payload: dict[str, Any]) -> str:
    """Render the 15-section unified trading report with provenance tags."""
    mkt = payload["market_information"]
    dq = payload["data_quality"]
    ind = payload.get("indicators", {})
    struct = payload.get("market_structure", {})
    sig = payload["signal"]
    risk = payload["risk_analysis"]
    mode = payload.get("analysis_mode", "quantitative_analysis")
    comp = payload.get("combined_comparison")

    support_reasons = list(sig.get("supporting_indicators", []))
    if comp and comp.get("agreements"):
        support_reasons.extend(comp["agreements"])
    against_reasons = list(payload.get("warnings", []))
    if comp and comp.get("disagreements"):
        against_reasons.extend(comp["disagreements"])

    final_decision = comp["recommended_decision"] if comp else sig["direction"]
    audit = payload.get("quantitative_audit")

    lines = [
        (
            f"1. **Market and timeframe**: {mkt['symbol']} ({mkt['market']}, "
            f"{mkt['timeframe']}) [user_provided]"
        ),
        f"2. **Analysis mode**: `{mode}`",
        (
            f"3. **Data quality**: valid=`{dq['valid']}`, bars=`{dq['valid_bars']}`, "
            f"range=`{dq['start_timestamp']}` -> `{dq['end_timestamp']}` "
            "[quantitatively_calculated]"
        ),
        (
            f"4. **Market direction**: regime=`{ind.get('market_regime', 'N/A')}`, "
            f"momentum=`{ind.get('momentum_state', 'N/A')}` [quantitatively_calculated]"
        ),
        (
            f"5. **Market structure**: trend=`{struct.get('trend_structure', 'N/A')}`, "
            f"BOS=`{struct.get('break_of_structure', 'None')}`, "
            f"CHoCH=`{struct.get('change_of_character', 'None')}` [quantitatively_calculated]"
        ),
        (
            f"6. **Indicator analysis**: RSI14=`{ind.get('rsi_14')}`, "
            f"EMA20=`{ind.get('ema_20')}`, ATR14=`{ind.get('atr_14')}` [quantitatively_calculated]"
        ),
        (
            f"7. **Strategy evaluation**: selected=`{sig.get('selected_strategy')}`, "
            f"evaluated={len(payload.get('strategy_results', []))} strategies "
            "[quantitatively_calculated]"
        ),
        f"8. **Entry**: `{sig.get('entry_price')}` [quantitatively_calculated]",
        f"9. **Stop loss**: `{sig.get('stop_loss')}` [quantitatively_calculated]",
        (
            f"10. **Targets**: TP1=`{sig.get('take_profit_1')}`, "
            f"TP2=`{sig.get('take_profit_2')}`, TP3=`{sig.get('take_profit_3')}` "
            "[quantitatively_calculated]"
        ),
        (
            f"11. **Risk/reward**: `{sig.get('risk_reward_ratio')}`, "
            f"size=`{risk.get('position_size_units')}` [quantitatively_calculated]"
        ),
        (
            f"12. **Confidence and uncertainty**: alignment_score=`{sig.get('confidence_score')}`; "
            + "; ".join(payload.get("analysis_limitations", []))
        ),
        "13. **Reasons supporting the decision**: "
        + ("; ".join(support_reasons) if support_reasons else "None"),
        "14. **Reasons against the decision**: "
        + ("; ".join(against_reasons) if against_reasons else "None"),
        f"15. **Final result**: `{final_decision}`"
        + (f" — {comp['comparison_summary']}" if comp else f" — {sig.get('explanation', '')}"),
    ]
    if comp:
        lines.append(
            f"    - **Visual context** [visually_estimated]: agreements={len(comp['agreements'])}, "
            f"disagreements={len(comp['disagreements'])}"
        )
    if audit is not None:
        orig_sig = audit.get("signal", {})
        lines.append(
            f"    - **Audit (rejected candidate parameters, not an approved trade)**: "
            f"quant_direction=`{orig_sig.get('direction')}`, "
            f"candidate_entry=`{orig_sig.get('entry_price')}`, "
            f"candidate_sl=`{orig_sig.get('stop_loss')}`"
        )
    return "\n".join(lines)


def analyze_combined(
    file_path: Path,
    visual_observations: Any,
    *,
    symbol: str = "UNKNOWN",
    asset_class: str = "crypto",
    timeframe: str = "1h",
    account_equity: float | None = None,
    risk_pct: float = 1.0,
    instrument_meta: dict[str, Any] | None = None,
    confirm_latest_closed: bool | None = None,
    exclude_unverified_latest: bool = False,
    exclude_incomplete: bool = True,
    min_risk_reward: float = MIN_RISK_REWARD,
) -> dict[str, Any]:
    """Run quantitative analysis and compare independently against visual screenshot notes."""
    quant = analyze_file(
        file_path,
        symbol=symbol,
        asset_class=asset_class,
        timeframe=timeframe,
        account_equity=account_equity,
        risk_pct=risk_pct,
        instrument_meta=instrument_meta,
        confirm_latest_closed=confirm_latest_closed,
        exclude_unverified_latest=exclude_unverified_latest,
        exclude_incomplete=exclude_incomplete,
        min_risk_reward=min_risk_reward,
    )
    comp = compare_visual_and_quantitative(visual_observations, quant)
    quant["analysis_mode"] = select_analysis_mode(has_screenshot=True, has_ohlcv=True)
    quant["visual_observations"] = visual_observations
    quant["combined_comparison"] = comp
    if comp.get("context_warnings"):
        quant["warnings"] = list(
            dict.fromkeys([*quant.get("warnings", []), *comp["context_warnings"]])
        )

    if comp["recommended_decision"] == "NO_TRADE" and quant["signal"]["direction"] != "NO_TRADE":
        quant["quantitative_audit"] = {
            "proposal_status": "rejected_candidate_parameters",
            "approved": False,
            "signal": dict(quant["signal"]),
            "risk_analysis": dict(quant["risk_analysis"]),
        }
        quant["signal"] = {
            "direction": "NO_TRADE",
            "selected_strategy": quant["signal"].get("selected_strategy"),
            "entry_price": None,
            "stop_loss": None,
            "take_profit_1": None,
            "take_profit_2": None,
            "take_profit_3": None,
            "risk_reward_ratio": None,
            "confidence_score": 0.0,
            "invalidation_conditions": [],
            "supporting_indicators": [],
            "explanation": comp["comparison_summary"],
        }
        quant["risk_analysis"] = {
            **quant["risk_analysis"],
            "risk_amount": None,
            "stop_distance": None,
            "stop_distance_pips": None,
            "stop_distance_pct": None,
            "risk_reward_ratio": None,
            "position_size_units": None,
            "warnings": list(
                dict.fromkeys(
                    [*quant["risk_analysis"].get("warnings", []), comp["comparison_summary"]]
                )
            ),
        }
    quant["readable_report"] = format_unified_report(quant)
    return quant


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="TradeMind AI standalone quantitative OHLCV analyzer (stdlib only)."
    )
    parser.add_argument("file", type=Path, help="Path to OHLCV CSV or JSON file.")
    parser.add_argument("--symbol", default="UNKNOWN", help="Instrument symbol (e.g. BTCUSDT).")
    parser.add_argument(
        "--market",
        default="crypto",
        choices=sorted([*MARKET_ALIASES.keys(), "auto"]),
        help="Asset class (or 'auto' for unambiguous symbol suggestion).",
    )
    parser.add_argument(
        "--timeframe", default="1h", help="Candle timeframe (e.g. 15m, 1h, 4h, 1d)."
    )
    parser.add_argument("--equity", type=float, default=None, help="Optional account equity.")
    parser.add_argument("--risk-pct", type=float, default=1.0, help="Risk percent per trade.")
    parser.add_argument(
        "--visual-json",
        type=Path,
        default=None,
        help="Optional JSON file of visual screenshot observations for combined analysis.",
    )
    parser.add_argument(
        "--instrument-json",
        type=Path,
        default=None,
        help=(
            "Optional JSON file with verified instrument metadata "
            "(pip_size, pip_value_per_lot, contract_multiplier, price_precision)."
        ),
    )
    parser.add_argument(
        "--price-precision", type=int, default=None, help="Optional price decimal precision."
    )
    parser.add_argument(
        "--pip-value", type=float, default=None, help="Optional verified forex pip value per lot."
    )
    parser.add_argument(
        "--contract-multiplier",
        type=float,
        default=None,
        help="Optional verified contract/point multiplier.",
    )
    parser.add_argument(
        "--account-currency",
        default=None,
        help="Optional account currency (e.g. USD, EUR).",
    )
    parser.add_argument(
        "--tick-size", type=float, default=None, help="Optional verified contract tick size."
    )
    parser.add_argument(
        "--tick-value", type=float, default=None, help="Optional verified contract tick value."
    )
    parser.add_argument(
        "--quantity-precision",
        type=int,
        default=None,
        help="Optional quantity decimal precision.",
    )
    parser.add_argument(
        "--quantity-step",
        type=float,
        default=None,
        help="Optional broker minimum quantity increment.",
    )
    parser.add_argument(
        "--confirm-latest-closed",
        action="store_true",
        help="Explicitly confirm that the latest candle is closed/complete.",
    )
    parser.add_argument(
        "--exclude-unverified-latest",
        action="store_true",
        help="Exclude the latest candle if completeness metadata is missing.",
    )
    parser.add_argument(
        "--min-rr",
        type=float,
        default=MIN_RISK_REWARD,
        help="Minimum required reward-to-risk ratio (default: 1.5).",
    )
    parser.add_argument(
        "--format",
        default="json",
        choices=("json", "report"),
        help="Output format (json or human-readable report).",
    )
    args = parser.parse_args(argv)

    try:
        inst_meta: dict[str, Any] = {}
        if args.instrument_json is not None:
            inst_meta.update(json.loads(args.instrument_json.read_text(encoding="utf-8")))
        if args.price_precision is not None:
            inst_meta["price_precision"] = args.price_precision
        if args.pip_value is not None:
            inst_meta["pip_value_per_lot"] = args.pip_value
        if args.contract_multiplier is not None:
            inst_meta["contract_multiplier"] = args.contract_multiplier
        if args.account_currency is not None:
            inst_meta["account_currency"] = args.account_currency
        if args.tick_size is not None:
            inst_meta["tick_size"] = args.tick_size
        if args.tick_value is not None:
            inst_meta["tick_value"] = args.tick_value
        if args.quantity_precision is not None:
            inst_meta["quantity_precision"] = args.quantity_precision
        if args.quantity_step is not None:
            inst_meta["quantity_step"] = args.quantity_step

        confirm_flag: bool | None = True if args.confirm_latest_closed else None
        if args.visual_json is not None:
            visual_obs = json.loads(args.visual_json.read_text(encoding="utf-8"))
            result = analyze_combined(
                args.file,
                visual_obs,
                symbol=args.symbol,
                asset_class=args.market,
                timeframe=args.timeframe,
                account_equity=args.equity,
                risk_pct=args.risk_pct,
                instrument_meta=inst_meta or None,
                confirm_latest_closed=confirm_flag,
                exclude_unverified_latest=args.exclude_unverified_latest,
                min_risk_reward=args.min_rr,
            )
        else:
            result = analyze_file(
                args.file,
                symbol=args.symbol,
                asset_class=args.market,
                timeframe=args.timeframe,
                account_equity=args.equity,
                risk_pct=args.risk_pct,
                instrument_meta=inst_meta or None,
                confirm_latest_closed=confirm_flag,
                exclude_unverified_latest=args.exclude_unverified_latest,
                min_risk_reward=args.min_rr,
            )
            result["analysis_mode"] = select_analysis_mode(has_screenshot=False, has_ohlcv=True)
            result["readable_report"] = format_unified_report(result)
    except (
        FileNotFoundError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        OSError,
        ValueError,
    ) as exc:
        err_payload = {
            "market_information": {
                "symbol": args.symbol,
                "market": args.market,
                "timeframe": args.timeframe,
                "data_source": "uploaded_ohlcv_dataset",
            },
            "data_quality": {"valid": False, "errors": [str(exc)], "warnings": []},
            "signal": {
                "direction": "NO_TRADE",
                "entry_price": None,
                "stop_loss": None,
                "take_profit_1": None,
                "take_profit_2": None,
                "take_profit_3": None,
                "risk_reward_ratio": None,
                "explanation": str(exc),
            },
            "warnings": [],
        }
        if args.format == "report":
            print(f"# TradeMind Error\n- **Decision**: `NO_TRADE`\n- **Error**: {exc}")
        else:
            print(json.dumps(err_payload, indent=2))
        return 1

    if args.format == "report":
        print(result["readable_report"])
    else:
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
