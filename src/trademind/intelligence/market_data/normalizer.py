"""Market Data Normalization & Data-Quality Scoring Engine."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field

from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.market_data.markets import is_expected_market_gap
from trademind.intelligence.market_data.schemas import DataFreshness

_TF_DELTAS: dict[Timeframe, timedelta] = {
    Timeframe.M1: timedelta(minutes=1),
    Timeframe.M5: timedelta(minutes=5),
    Timeframe.M15: timedelta(minutes=15),
    Timeframe.M30: timedelta(minutes=30),
    Timeframe.H1: timedelta(hours=1),
    Timeframe.H4: timedelta(hours=4),
    Timeframe.D1: timedelta(days=1),
    Timeframe.W1: timedelta(weeks=1),
}


class DataQualityTier(StrEnum):
    FRESH_VERIFIED = "fresh_verified"
    FRESH_PARTIAL = "fresh_partial"
    STALE = "stale"
    MISSING = "missing"
    INVALID = "invalid"


class NormalizedCandle(BaseModel):
    """Unified normalized OHLCV candle with open/close/retrieval times and provenance."""

    symbol: str
    raw_symbol: str = ""
    asset_class: AssetClass
    exchange_or_provider: str
    open: float = Field(gt=0.0)
    high: float = Field(gt=0.0)
    low: float = Field(gt=0.0)
    close: float = Field(gt=0.0)
    volume: float = Field(ge=0.0)
    timestamp: datetime
    open_timestamp: datetime
    close_timestamp: datetime
    retrieval_timestamp: datetime
    timeframe: Timeframe
    data_source: str
    currency: str = "USD"
    is_completed: bool = True
    freshness: DataFreshness

    def to_ohlcv_bar(self) -> OHLCVBar:
        return OHLCVBar(
            symbol=self.symbol,
            timeframe=self.timeframe,
            timestamp=self.timestamp,
            open=self.open,
            high=self.high,
            low=self.low,
            close=self.close,
            volume=self.volume,
        )


class NormalizationResult(BaseModel):
    """Output of MarketDataNormalizer with explicit quality tier, warnings, and audit counts."""

    symbol: str
    asset_class: AssetClass
    provider: str
    candles: list[NormalizedCandle] = Field(default_factory=list)
    quality_tier: DataQualityTier
    quality_score: float = Field(ge=0.0, le=1.0)
    duplicates_removed: int = 0
    invalid_rejected: int = 0
    incomplete_excluded: int = 0
    gap_count: int = 0
    outlier_count: int = 0
    out_of_order_detected: bool = False
    issues: list[str] = Field(default_factory=list)


def normalize_symbol_format(symbol: str, asset_class: AssetClass) -> str:
    cleaned = symbol.strip().upper().replace("-", "/")
    if asset_class == AssetClass.CRYPTO and "/" not in cleaned and cleaned.endswith("USDT"):
        return cleaned
    return cleaned.replace("/", "") if asset_class == AssetClass.CRYPTO else cleaned


class MarketDataNormalizer:
    """Validates, deduplicates, sorts, detects gaps/outliers/forming candles, and scores OHLCV."""

    def normalize(
        self,
        raw_bars: list[OHLCVBar],
        *,
        asset_class: AssetClass,
        provider: str,
        exchange_or_provider: str | None = None,
        currency: str = "USD",
        now: datetime | None = None,
        max_age_seconds: float = 7200.0,
        exclude_incomplete: bool = True,
        outlier_return_threshold: float = 0.25,
        source_providers: set[str] | None = None,
    ) -> NormalizationResult:
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        issues: list[str] = []

        if source_providers and len(source_providers) > 1:
            raise MarketDataError(
                "Refusing to mix OHLCV bars from multiple providers without reconciliation.",
                context={"providers": sorted(source_providers)},
            )

        if not raw_bars:
            return NormalizationResult(
                symbol="",
                asset_class=asset_class,
                provider=provider,
                quality_tier=DataQualityTier.MISSING,
                quality_score=0.0,
                issues=["No OHLCV candles supplied."],
            )

        raw_sym = raw_bars[0].symbol
        symbol = normalize_symbol_format(raw_sym, asset_class)
        seen_ts: set[datetime] = set()
        valid_bars: list[OHLCVBar] = []
        duplicates = 0
        invalid = 0
        incomplete_excluded = 0
        out_of_order = False
        prev_ts: datetime | None = None

        for bar in raw_bars:
            ts = (
                bar.timestamp.astimezone(UTC)
                if bar.timestamp.tzinfo
                else bar.timestamp.replace(tzinfo=UTC)
            )
            if (
                bar.open <= 0
                or bar.high <= 0
                or bar.low <= 0
                or bar.close <= 0
                or bar.volume < 0
                or bar.high < max(bar.open, bar.close, bar.low)
                or bar.low > min(bar.open, bar.close, bar.high)
            ):
                invalid += 1
                continue
            if ts in seen_ts:
                duplicates += 1
                continue
            seen_ts.add(ts)
            if prev_ts is not None and ts < prev_ts:
                out_of_order = True
            prev_ts = ts

            close_ts = ts + _TF_DELTAS[bar.timeframe]
            if exclude_incomplete and close_ts > ref_now:
                incomplete_excluded += 1
                continue

            valid_bars.append(bar.model_copy(update={"symbol": symbol, "timestamp": ts}))

        if not valid_bars:
            return NormalizationResult(
                symbol=symbol,
                asset_class=asset_class,
                provider=provider,
                quality_tier=DataQualityTier.INVALID,
                quality_score=0.0,
                duplicates_removed=duplicates,
                invalid_rejected=invalid,
                incomplete_excluded=incomplete_excluded,
                issues=["No valid completed OHLCV candles available after validation."],
            )

        valid_bars.sort(key=lambda b: b.timestamp)

        # Detect timeframe gaps and outliers without silently modifying values
        gap_count = 0
        outlier_count = 0
        expected_sec = _TF_DELTAS[valid_bars[0].timeframe].total_seconds()
        for i in range(1, len(valid_bars)):
            dt_sec = (valid_bars[i].timestamp - valid_bars[i - 1].timestamp).total_seconds()
            if (
                valid_bars[i].timeframe not in (Timeframe.D1, Timeframe.W1)
                and dt_sec > expected_sec * 1.5
                and not is_expected_market_gap(
                    asset_class, valid_bars[i - 1].timestamp, valid_bars[i].timestamp
                )
            ):
                gap_count += 1
            prev_close = valid_bars[i - 1].close
            if (
                prev_close > 0
                and abs(valid_bars[i].close - prev_close) / prev_close >= outlier_return_threshold
            ):
                outlier_count += 1

        zero_vol_count = sum(1 for b in valid_bars if b.volume == 0.0)
        age_sec = max(0.0, (ref_now - valid_bars[-1].timestamp).total_seconds())
        is_stale = age_sec > max_age_seconds
        freshness = DataFreshness.STALE if is_stale else DataFreshness.REAL_TIME

        if duplicates:
            issues.append(f"Removed {duplicates} duplicate candle(s).")
        if invalid:
            issues.append(f"Rejected {invalid} invalid OHLC candle(s).")
        if incomplete_excluded:
            issues.append(f"Excluded {incomplete_excluded} forming/incomplete candle(s).")
        if out_of_order:
            issues.append("Sorted out-of-order candle timestamps chronologically.")
        if gap_count:
            issues.append(f"Detected {gap_count} unexpected timeframe gap(s).")
        if outlier_count:
            pct = outlier_return_threshold * 100
            issues.append(f"Detected {outlier_count} price outlier bar(s) (>= {pct:.0f}% jump).")
        if zero_vol_count > 0 and provider != "coingecko":
            issues.append(f"Detected {zero_vol_count} zero-volume candle(s).")
        if is_stale:
            issues.append(
                f"Latest candle age ({age_sec:.0f}s) exceeds "
                f"max_age_seconds ({max_age_seconds:.0f}s)."
            )

        score = 1.0
        if invalid > 0:
            score -= min(0.4, invalid * 0.1)
        if duplicates > 0:
            score -= min(0.2, duplicates * 0.05)
        if out_of_order:
            score -= 0.1
        if gap_count > 0:
            score -= min(0.2, gap_count * 0.05)
        if outlier_count > 0:
            score -= min(0.2, outlier_count * 0.05)
        if is_stale:
            score = min(score, 0.45)
        score = round(max(0.0, score), 4)

        if is_stale:
            tier = DataQualityTier.STALE
        elif issues:
            tier = DataQualityTier.FRESH_PARTIAL
        else:
            tier = DataQualityTier.FRESH_VERIFIED

        candles = [
            NormalizedCandle(
                symbol=b.symbol,
                raw_symbol=raw_sym,
                asset_class=asset_class,
                exchange_or_provider=exchange_or_provider or provider,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
                timestamp=b.timestamp,
                open_timestamp=b.timestamp,
                close_timestamp=b.timestamp + _TF_DELTAS[b.timeframe],
                retrieval_timestamp=ref_now,
                timeframe=b.timeframe,
                data_source=provider,
                currency=currency,
                is_completed=(b.timestamp + _TF_DELTAS[b.timeframe]) <= ref_now,
                freshness=freshness,
            )
            for b in valid_bars
        ]

        return NormalizationResult(
            symbol=symbol,
            asset_class=asset_class,
            provider=provider,
            candles=candles,
            quality_tier=tier,
            quality_score=score,
            duplicates_removed=duplicates,
            invalid_rejected=invalid,
            incomplete_excluded=incomplete_excluded,
            gap_count=gap_count,
            outlier_count=outlier_count,
            out_of_order_detected=out_of_order,
            issues=issues,
        )
