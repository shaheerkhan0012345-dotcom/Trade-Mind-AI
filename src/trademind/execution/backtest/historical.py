"""Phase 19.1: Historical Data Engine, Multi-Position Causal Backtester, and Reproducibility."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator

from trademind.core.exceptions import ExecutionError
from trademind.core.models import AssetClass, OHLCVBar, OrderSide, OrderType, Timeframe
from trademind.core.persistence import (
    CURRENT_SCHEMA_VERSION,
    atomic_write_text,
    migrate_versioned_dict,
    safe_read_json,
)
from trademind.execution.backtest.engine import BacktestOrderIntent
from trademind.execution.backtest.metrics import (
    BacktestResult,
    BacktestTrade,
    compute_performance_metrics,
)
from trademind.execution.backtest.simulation import (
    ExecutionRecord,
    FeeSchedule,
    FinancingConfig,
    InstrumentConstraints,
    PositionSizingConfig,
    SimulatedOrderIntent,
    SlippageConfig,
    calculate_position_size,
    try_fill_entry_on_bar,
)
from trademind.intelligence.analysis.engine import TIMEFRAME_DURATIONS
from trademind.intelligence.market_data.markets import MARKET_PROFILES
from trademind.intelligence.strategy.regime_intelligence import (
    ADVANCED_STRATEGY_REGISTRY,
    AdvancedStrategyEngine,
)
from trademind.intelligence.strategy.schemas import TradeDecision


class DatasetCoverageReport(BaseModel):
    """Data validation, gap/duplicate detection, and market-coverage summary."""

    dataset_id: str
    symbol: str
    asset_class: AssetClass
    timeframe: Timeframe
    provider: str = "local"
    total_input_rows: int = 0
    valid_closed_bars: int = 0
    duplicate_bars_removed: int = 0
    invalid_bars_rejected: int = 0
    incomplete_bars_filtered: int = 0
    missing_candle_gaps: int = 0
    missing_gap_timestamps: list[datetime] = Field(default_factory=list)
    start_timestamp: datetime | None = None
    end_timestamp: datetime | None = None
    directly_tradable: bool = True
    market_limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class HistoricalDataset(BaseModel):
    """Validated, chronological, deduplicated historical OHLCV dataset."""

    bars: list[OHLCVBar] = Field(default_factory=list)
    coverage: DatasetCoverageReport


def _parse_timestamp(raw: str | datetime) -> datetime:
    if isinstance(raw, datetime):
        return raw.astimezone(UTC) if raw.tzinfo else raw.replace(tzinfo=UTC)
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)


def _hash_ohlcv(bars: list[OHLCVBar]) -> str:
    payload = "|".join(
        f"{b.timestamp.isoformat()},{b.open},{b.high},{b.low},{b.close},{b.volume}" for b in bars
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class HistoricalDataEngine:
    """Loads, normalizes, validates, and summarizes historical OHLCV datasets."""

    def load_from_file(
        self,
        path: str | Path,
        *,
        symbol: str,
        asset_class: AssetClass,
        timeframe: Timeframe,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        as_of: datetime | None = None,
    ) -> HistoricalDataset:
        """Load historical OHLCV candles from a local CSV or JSON file."""
        file_path = Path(path)
        if not file_path.exists():
            raise ExecutionError(f"Historical dataset file not found: {file_path}")

        raw_rows: list[dict[str, Any]] = []
        if file_path.suffix.lower() == ".json":
            loaded = json.loads(file_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, list):
                raise ExecutionError("JSON historical dataset must be a list of OHLCV objects.")
            raw_rows = loaded
        elif file_path.suffix.lower() == ".csv":
            with file_path.open("r", encoding="utf-8", newline="") as fh:
                raw_rows = list(csv.DictReader(fh))
        else:
            raise ExecutionError(f"Unsupported dataset format: {file_path.suffix}")

        return self.prepare_dataset(
            raw_rows,
            symbol=symbol,
            asset_class=asset_class,
            timeframe=timeframe,
            provider=f"file:{file_path.name}",
            start_date=start_date,
            end_date=end_date,
            as_of=as_of,
        )

    def fetch_from_adapter(
        self,
        adapter: Any,
        *,
        symbol: str,
        asset_class: AssetClass,
        timeframe: Timeframe,
        limit: int = 500,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        as_of: datetime | None = None,
    ) -> HistoricalDataset:
        """Retrieve and validate historical candles from a MarketDataAdapter."""
        provider = getattr(adapter, "provider_name", "adapter")
        bars = adapter.fetch_ohlcv(symbol, timeframe, limit=limit)
        return self.prepare_dataset(
            bars,
            symbol=symbol,
            asset_class=asset_class,
            timeframe=timeframe,
            provider=str(provider),
            start_date=start_date,
            end_date=end_date,
            as_of=as_of,
        )

    def prepare_dataset(
        self,
        records: Sequence[OHLCVBar | dict[str, Any]],
        *,
        symbol: str,
        asset_class: AssetClass,
        timeframe: Timeframe,
        provider: str = "local",
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        as_of: datetime | None = None,
    ) -> HistoricalDataset:
        """Normalize, validate, deduplicate, gap-check, and date-filter OHLCV records."""
        profile = MARKET_PROFILES[asset_class]
        warnings: list[str] = []
        market_limits = list(profile.notes)
        directly_tradable = asset_class != AssetClass.INDEX
        if not directly_tradable:
            warnings.append(
                "Cash index data is a non-tradable reference series; "
                "use a derivative/ETF proxy for realistic execution."
            )
        if timeframe not in profile.supported_timeframes:
            warnings.append(
                f"Timeframe '{timeframe.value}' is not in supported timeframes "
                f"for {asset_class.value}."
            )

        ref_now = _parse_timestamp(as_of) if as_of is not None else None
        s_dt = _parse_timestamp(start_date) if start_date is not None else None
        e_dt = _parse_timestamp(end_date) if end_date is not None else None
        duration = TIMEFRAME_DURATIONS[timeframe]

        invalid_count = 0
        incomplete_count = 0
        dedup_map: dict[datetime, OHLCVBar] = {}
        duplicate_count = 0

        for item in records:
            try:
                if isinstance(item, OHLCVBar):
                    ts = _parse_timestamp(item.timestamp)
                    o, h, lo, c, v = item.open, item.high, item.low, item.close, item.volume
                    sym = item.symbol
                else:
                    ts = _parse_timestamp(item["timestamp"])
                    o = float(item["open"])
                    h = float(item["high"])
                    lo = float(item["low"])
                    c = float(item["close"])
                    v = float(item.get("volume", 0.0))
                    sym = str(item.get("symbol", symbol))
            except Exception:
                invalid_count += 1
                continue

            if not all(math.isfinite(x) for x in (o, h, lo, c, v)):
                invalid_count += 1
                continue
            if o <= 0 or h <= 0 or lo <= 0 or c <= 0 or v < 0:
                invalid_count += 1
                continue
            if h < lo or h < max(o, c) or lo > min(o, c):
                invalid_count += 1
                continue

            if ref_now is not None and (ts + duration) > ref_now:
                incomplete_count += 1
                continue

            if s_dt is not None and ts < s_dt:
                continue
            if e_dt is not None and ts > e_dt:
                continue

            bar = OHLCVBar(
                symbol=sym,
                timeframe=timeframe,
                timestamp=ts,
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=v,
            )
            if ts in dedup_map:
                duplicate_count += 1
            dedup_map[ts] = bar

        ordered = [dedup_map[k] for k in sorted(dedup_map)]

        # Detect missing candle gaps
        gap_timestamps: list[datetime] = []
        for idx in range(1, len(ordered)):
            prev_ts = ordered[idx - 1].timestamp
            cur_ts = ordered[idx].timestamp
            diff = cur_ts - prev_ts
            if diff > duration:
                # For markets with weekend closures, ignore standard 48h weekend gap on <=4h TFs
                is_weekend_gap = (
                    profile.has_weekend_closure
                    and prev_ts.weekday() == 4
                    and cur_ts.weekday() in (6, 0)
                    and diff.total_seconds() <= 54 * 3600
                )
                if not is_weekend_gap:
                    gap_timestamps.append(prev_ts + duration)

        if invalid_count:
            warnings.append(f"Rejected {invalid_count} invalid OHLCV bar(s).")
        if duplicate_count:
            warnings.append(f"Deduplicated {duplicate_count} duplicate timestamp bar(s).")
        if incomplete_count:
            warnings.append(f"Filtered {incomplete_count} incomplete/future bar(s).")
        if gap_timestamps:
            warnings.append(f"Detected {len(gap_timestamps)} missing candle gap(s).")

        ds_id = f"DS-{symbol}-{timeframe.value}-{_hash_ohlcv(ordered)}" if ordered else "DS-EMPTY"
        coverage = DatasetCoverageReport(
            dataset_id=ds_id,
            symbol=symbol,
            asset_class=asset_class,
            timeframe=timeframe,
            provider=provider,
            total_input_rows=len(records),
            valid_closed_bars=len(ordered),
            duplicate_bars_removed=duplicate_count,
            invalid_bars_rejected=invalid_count,
            incomplete_bars_filtered=incomplete_count,
            missing_candle_gaps=len(gap_timestamps),
            missing_gap_timestamps=gap_timestamps,
            start_timestamp=ordered[0].timestamp if ordered else None,
            end_timestamp=ordered[-1].timestamp if ordered else None,
            directly_tradable=directly_tradable,
            market_limitations=market_limits,
            warnings=warnings,
        )
        return HistoricalDataset(bars=ordered, coverage=coverage)


class HistoricalBacktestConfig(BaseModel):
    """Validated configuration for historical strategy backtesting."""

    initial_capital: float = Field(default=100_000.0, gt=0.0)
    symbol: str = Field(min_length=1, max_length=32)
    asset_class: AssetClass
    timeframe: Timeframe
    start_date: datetime | None = None
    end_date: datetime | None = None
    strategy_id: str = "trend_following"
    strategy_params: dict[str, Any] = Field(default_factory=dict)
    risk_per_trade_pct: float = Field(default=1.0, gt=0.0, le=10.0)
    max_open_positions: int = Field(default=1, ge=1, le=20)
    fee_bps_per_side: float = Field(default=5.0, ge=0.0, le=500.0)
    slippage_bps_per_side: float = Field(default=3.0, ge=0.0, le=500.0)
    spread_bps: float = Field(default=2.0, ge=0.0, le=500.0)
    fee_schedule: FeeSchedule | None = None
    slippage_config: SlippageConfig | None = None
    sizing_config: PositionSizingConfig | None = None
    instrument_constraints: InstrumentConstraints = Field(default_factory=InstrumentConstraints)
    financing_config: FinancingConfig = Field(default_factory=FinancingConfig)
    min_warmup_bars: int = Field(default=50, ge=10, le=500)
    periods_per_year: int = Field(default=252, ge=1, le=10_000)

    @model_validator(mode="after")
    def _validate_dates_and_strategy(self) -> HistoricalBacktestConfig:
        if (
            self.start_date is not None
            and self.end_date is not None
            and _parse_timestamp(self.start_date) >= _parse_timestamp(self.end_date)
        ):
            raise ValueError("start_date must be strictly before end_date.")
        if (
            self.strategy_id != "custom_callback"
            and self.strategy_id not in ADVANCED_STRATEGY_REGISTRY
        ):
            raise ValueError(f"Unknown strategy_id: '{self.strategy_id}'.")
        return self


class BacktestRecord(BaseModel):
    """Complete reproducible backtest record persisted to disk."""

    backtest_id: str
    strategy_name: str
    strategy_version: str
    configuration: HistoricalBacktestConfig
    dataset_id: str
    coverage: DatasetCoverageReport
    date_range: dict[str, str | None]
    execution_assumptions: dict[str, Any]
    started_at: datetime
    completed_at: datetime
    result: BacktestResult
    execution_records: list[ExecutionRecord] = Field(default_factory=list)
    rejected_orders: list[str] = Field(default_factory=list)
    ambiguous_bars_count: int = 0


class BacktestStore:
    """Atomic, versioned JSON persistence for reproducible backtest records."""

    def __init__(self, store_dir: str | Path = "data/backtests") -> None:
        self._dir = Path(store_dir)

    def save(self, record: BacktestRecord) -> Path:
        path = self._dir / f"{record.backtest_id}.json"
        payload = record.model_dump(mode="json")
        payload["schema_version"] = CURRENT_SCHEMA_VERSION
        atomic_write_text(path, json.dumps(payload, indent=2))
        return path

    def load(self, backtest_id: str) -> BacktestRecord:
        path = self._dir / f"{backtest_id}.json"
        raw = safe_read_json(path)
        migrated = migrate_versioned_dict(raw)
        return BacktestRecord.model_validate(migrated)


class _OpenPosition(BaseModel):
    order_id: str
    order_type: OrderType = OrderType.MARKET
    requested_entry: float
    side: OrderSide
    qty: float
    entry_price: float
    entry_fee: float = 0.0
    entry_slippage_cost: float = 0.0
    entry_time: datetime
    stop_loss: float
    take_profit: float


class _PendingOrder(BaseModel):
    intent: SimulatedOrderIntent
    remaining_bars: int
    requested_entry: float


class HistoricalBacktestRunner:
    """Chronological, multi-position, no-lookahead historical backtesting engine."""

    def __init__(
        self,
        *,
        data_engine: HistoricalDataEngine | None = None,
        strategy_engine: AdvancedStrategyEngine | None = None,
        store: BacktestStore | None = None,
    ) -> None:
        self._data = data_engine or HistoricalDataEngine()
        self._strategy = strategy_engine or AdvancedStrategyEngine()
        self._store = store

    def run(
        self,
        dataset: HistoricalDataset,
        config: HistoricalBacktestConfig,
        *,
        custom_strategy: Any | None = None,
        persist: bool = False,
    ) -> BacktestRecord:
        """Execute a causal backtest over validated historical bars."""
        started_at = datetime.now(tz=UTC)
        bars = dataset.bars
        if len(bars) < max(3, config.min_warmup_bars + 2):
            raise ExecutionError(
                f"Insufficient bars ({len(bars)}) for warmup ({config.min_warmup_bars}) "
                "and simulation."
            )

        profile = MARKET_PROFILES[config.asset_class]
        if config.timeframe not in profile.supported_timeframes:
            raise ExecutionError(
                f"Timeframe '{config.timeframe.value}' is not supported for "
                f"{config.asset_class.value}."
            )

        strat_version = (
            ADVANCED_STRATEGY_REGISTRY[config.strategy_id].version
            if config.strategy_id in ADVANCED_STRATEGY_REGISTRY
            else "custom-1.0.0"
        )

        fee_sched = config.fee_schedule or FeeSchedule(
            maker_fee_bps=config.fee_bps_per_side,
            taker_fee_bps=config.fee_bps_per_side,
        )
        slip_cfg = config.slippage_config or SlippageConfig(
            fixed_slippage_bps=config.slippage_bps_per_side,
            spread_bps=config.spread_bps,
        )
        sizing_cfg = config.sizing_config or PositionSizingConfig(
            risk_per_trade_pct=config.risk_per_trade_pct,
        )
        constraints = config.instrument_constraints
        fin_cfg = config.financing_config

        equity = config.initial_capital
        equity_curve = [equity]
        trades: list[BacktestTrade] = []
        exec_records: list[ExecutionRecord] = []
        rejected_orders: list[str] = []
        ambiguous_bars = 0
        open_positions: list[_OpenPosition] = []
        pending_orders: list[_PendingOrder] = []
        sim_notes: list[str] = [slip_cfg.assumption_note]

        def _apply_slip(px: float, side: OrderSide, bps: float, *, is_entry: bool) -> float:
            if is_entry:
                mult = 1.0 + bps / 10_000.0 if side == OrderSide.BUY else 1.0 - bps / 10_000.0
            else:
                mult = 1.0 - bps / 10_000.0 if side == OrderSide.BUY else 1.0 + bps / 10_000.0
            return px * mult

        def _close_pos(
            pos: _OpenPosition,
            raw_exit_px: float,
            exit_bar: OHLCVBar,
            reason: str,
        ) -> None:
            nonlocal equity
            exit_bps, exit_notes = slip_cfg.estimate_bps(exit_bar, order_qty=pos.qty)
            for n in exit_notes:
                if n not in sim_notes:
                    sim_notes.append(n)
            exit_px = _apply_slip(raw_exit_px, pos.side, exit_bps, is_entry=False)
            exit_slip_cost = abs(exit_px - raw_exit_px) * pos.qty * constraints.contract_multiplier
            exit_notional = exit_px * pos.qty * constraints.contract_multiplier
            exit_fee = fee_sched.compute_fee(exit_notional, is_maker=False)
            total_fees = pos.entry_fee + exit_fee
            total_slip = pos.entry_slippage_cost + exit_slip_cost
            fin_cost = fin_cfg.compute_cost(
                asset_class=config.asset_class,
                side=pos.side,
                notional=pos.entry_price * pos.qty * constraints.contract_multiplier,
                entry_time=pos.entry_time,
                exit_time=exit_bar.timestamp,
            )
            gross = (
                (exit_px - pos.entry_price) * pos.qty * constraints.contract_multiplier
                if pos.side == OrderSide.BUY
                else (pos.entry_price - exit_px) * pos.qty * constraints.contract_multiplier
            )
            net = gross - total_fees - fin_cost
            risk_u = abs(pos.entry_price - pos.stop_loss) * constraints.contract_multiplier
            r_mult = (net / (risk_u * pos.qty)) if risk_u > 0 and pos.qty > 0 else 0.0
            equity += net
            trades.append(
                BacktestTrade(
                    symbol=exit_bar.symbol,
                    side=pos.side,
                    entry_time=pos.entry_time,
                    exit_time=exit_bar.timestamp,
                    entry_price=round(pos.entry_price, 6),
                    exit_price=round(exit_px, 6),
                    quantity=round(pos.qty, 6),
                    stop_loss=pos.stop_loss,
                    take_profit=pos.take_profit,
                    gross_pnl=round(gross, 2),
                    fees_and_slippage=round(total_fees + total_slip, 2),
                    net_pnl=round(net, 2),
                    r_multiple=round(r_mult, 3),
                    exit_reason=reason,
                )
            )
            exec_records.append(
                ExecutionRecord(
                    order_id=pos.order_id,
                    symbol=exit_bar.symbol,
                    side=pos.side,
                    order_type=pos.order_type,
                    requested_entry=round(pos.requested_entry, 6),
                    simulated_fill_price=round(pos.entry_price, 6),
                    filled_quantity=round(pos.qty, 6),
                    fees=round(total_fees, 4),
                    fee_source=fee_sched.fee_source,
                    slippage_cost=round(total_slip, 4),
                    financing_cost=round(fin_cost, 4),
                    exit_price=round(exit_px, 6),
                    gross_pnl=round(gross, 4),
                    net_pnl=round(net, 4),
                    execution_reason=reason,
                    entry_time=pos.entry_time,
                    exit_time=exit_bar.timestamp,
                )
            )

        for i, bar in enumerate(bars):
            # 1. Fill pending orders from bar i-1+ on bar i (zero look-ahead)
            next_pending: list[_PendingOrder] = []
            for p_ord in pending_orders:
                if len(open_positions) >= config.max_open_positions:
                    continue
                raw_fill, is_maker, _ = try_fill_entry_on_bar(p_ord.intent, bar)
                if raw_fill is None:
                    if p_ord.remaining_bars > 1:
                        next_pending.append(
                            _PendingOrder(
                                intent=p_ord.intent,
                                remaining_bars=p_ord.remaining_bars - 1,
                                requested_entry=p_ord.requested_entry,
                            )
                        )
                    continue

                if p_ord.intent.quantity is not None:
                    qty = p_ord.intent.quantity
                    rej_reason = None if qty > 0 else "Non-positive explicit quantity."
                else:
                    qty, rej_reason = calculate_position_size(
                        equity=equity,
                        entry_price=raw_fill,
                        stop_loss=p_ord.intent.stop_loss,
                        sizing=sizing_cfg,
                        constraints=constraints,
                        atr_value=p_ord.intent.atr_value,
                    )
                if rej_reason is not None or qty <= 0:
                    rejected_orders.append(rej_reason or "Invalid order quantity.")
                    continue

                entry_bps, entry_notes = slip_cfg.estimate_bps(bar, order_qty=qty)
                for n in entry_notes:
                    if n not in sim_notes:
                        sim_notes.append(n)
                fill_px = (
                    raw_fill
                    if is_maker
                    else _apply_slip(raw_fill, p_ord.intent.side, entry_bps, is_entry=True)
                )
                entry_slip = abs(fill_px - raw_fill) * qty * constraints.contract_multiplier
                entry_notional = fill_px * qty * constraints.contract_multiplier
                entry_fee = fee_sched.compute_fee(entry_notional, is_maker=is_maker)
                open_positions.append(
                    _OpenPosition(
                        order_id=f"ORD-{uuid.uuid4().hex[:8].upper()}",
                        order_type=p_ord.intent.order_type,
                        requested_entry=p_ord.requested_entry,
                        side=p_ord.intent.side,
                        qty=qty,
                        entry_price=fill_px,
                        entry_fee=entry_fee,
                        entry_slippage_cost=entry_slip,
                        entry_time=bar.timestamp,
                        stop_loss=p_ord.intent.stop_loss,
                        take_profit=p_ord.intent.take_profit,
                    )
                )
            pending_orders = next_pending

            # 2. Check gap-through-stop, intrabar SL/TP, and ambiguity (conservative SL first)
            remaining: list[_OpenPosition] = []
            for pos in open_positions:
                raw_exit: float | None = None
                reason = ""
                if pos.side == OrderSide.BUY:
                    sl_hit = bar.low <= pos.stop_loss
                    tp_hit = bar.high >= pos.take_profit
                    if bar.open <= pos.stop_loss:
                        raw_exit = bar.open
                        reason = "gap_stop_loss"
                    elif sl_hit and tp_hit:
                        ambiguous_bars += 1
                        raw_exit = pos.stop_loss
                        reason = "stop_loss_ambiguous_bar"
                    elif sl_hit:
                        raw_exit = pos.stop_loss
                        reason = "stop_loss"
                    elif bar.open >= pos.take_profit:
                        raw_exit = bar.open
                        reason = "take_profit"
                    elif tp_hit:
                        raw_exit = pos.take_profit
                        reason = "take_profit"
                else:
                    sl_hit = bar.high >= pos.stop_loss
                    tp_hit = bar.low <= pos.take_profit
                    if bar.open >= pos.stop_loss:
                        raw_exit = bar.open
                        reason = "gap_stop_loss"
                    elif sl_hit and tp_hit:
                        ambiguous_bars += 1
                        raw_exit = pos.stop_loss
                        reason = "stop_loss_ambiguous_bar"
                    elif sl_hit:
                        raw_exit = pos.stop_loss
                        reason = "stop_loss"
                    elif bar.open <= pos.take_profit:
                        raw_exit = bar.open
                        reason = "take_profit"
                    elif tp_hit:
                        raw_exit = pos.take_profit
                        reason = "take_profit"

                if raw_exit is not None:
                    _close_pos(pos, raw_exit, bar, reason)
                else:
                    remaining.append(pos)
            open_positions = remaining
            equity_curve.append(round(equity, 2))

            # 3. Evaluate strategy strictly on history[: i + 1]
            if (
                i + 1 >= config.min_warmup_bars
                and i < len(bars) - 1
                and len(open_positions) < config.max_open_positions
            ):
                history = bars[: i + 1]
                if custom_strategy is not None:
                    raw_intent = custom_strategy(history)
                    if isinstance(raw_intent, BacktestOrderIntent):
                        sim_int = SimulatedOrderIntent(
                            side=raw_intent.side,
                            order_type=OrderType.MARKET,
                            quantity=raw_intent.quantity,
                            stop_loss=raw_intent.stop_loss,
                            take_profit=raw_intent.take_profit,
                        )
                        pending_orders.append(
                            _PendingOrder(
                                intent=sim_int,
                                remaining_bars=1,
                                requested_entry=bar.close,
                            )
                        )
                    elif isinstance(raw_intent, SimulatedOrderIntent):
                        req_px = raw_intent.limit_price or raw_intent.stop_price or bar.close
                        pending_orders.append(
                            _PendingOrder(
                                intent=raw_intent,
                                remaining_bars=raw_intent.expires_after_bars,
                                requested_entry=req_px,
                            )
                        )
                else:
                    rep = self._strategy.evaluate(
                        config.symbol,
                        config.asset_class,
                        config.timeframe,
                        history,
                        as_of=bar.timestamp + TIMEFRAME_DURATIONS[config.timeframe],
                        strategy_ids={config.strategy_id},
                    )
                    match = next(
                        (
                            ev
                            for ev in rep.evaluations
                            if ev.strategy_id == config.strategy_id
                            and ev.eligible
                            and ev.direction in (TradeDecision.LONG, TradeDecision.SHORT)
                        ),
                        None,
                    )
                    if (
                        match is not None
                        and match.entry_price is not None
                        and match.stop_loss is not None
                        and match.take_profit is not None
                    ):
                        side = (
                            OrderSide.BUY
                            if match.direction == TradeDecision.LONG
                            else OrderSide.SELL
                        )
                        sim_int = SimulatedOrderIntent(
                            side=side,
                            order_type=OrderType.MARKET,
                            quantity=None,
                            stop_loss=match.stop_loss,
                            take_profit=match.take_profit,
                            atr_value=rep.regime.features.atr,
                        )
                        pending_orders.append(
                            _PendingOrder(
                                intent=sim_int,
                                remaining_bars=1,
                                requested_entry=match.entry_price,
                            )
                        )

        # 4. Close any open positions at final bar close
        final_bar = bars[-1]
        for pos in open_positions:
            _close_pos(pos, final_bar.close, final_bar, "end_of_data")
        if open_positions:
            equity_curve[-1] = round(equity, 2)

        metrics = compute_performance_metrics(
            trades,
            equity_curve,
            bars_processed=len(bars),
            periods_per_year=config.periods_per_year,
        )
        notes = list(dataset.coverage.warnings) + sim_notes
        notes.append(
            "Simulated historical backtest; conservative SL-first ordering on ambiguous bars."
        )
        bt_result = BacktestResult(
            simulated=True,
            initial_capital=config.initial_capital,
            final_equity=round(equity, 2),
            bars_processed=len(bars),
            trades=trades,
            equity_curve=equity_curve,
            metrics=metrics,
            notes=notes,
        )

        completed_at = datetime.now(tz=UTC)
        bt_id = f"BT-{uuid.uuid4().hex[:10].upper()}"
        record = BacktestRecord(
            backtest_id=bt_id,
            strategy_name=config.strategy_id,
            strategy_version=strat_version,
            configuration=config,
            dataset_id=dataset.coverage.dataset_id,
            coverage=dataset.coverage,
            date_range={
                "start": dataset.coverage.start_timestamp.isoformat()
                if dataset.coverage.start_timestamp
                else None,
                "end": dataset.coverage.end_timestamp.isoformat()
                if dataset.coverage.end_timestamp
                else None,
            },
            execution_assumptions={
                "fill_model": "next_bar_open_and_order_types",
                "conservative_sl_first": True,
                "fee_schedule": fee_sched.model_dump(mode="json"),
                "slippage_model": slip_cfg.model_dump(mode="json"),
                "sizing_mode": sizing_cfg.mode.value,
                "financing_available": fin_cfg.financing_data_available,
                "max_open_positions": config.max_open_positions,
            },
            started_at=started_at,
            completed_at=completed_at,
            result=bt_result,
            execution_records=exec_records,
            rejected_orders=rejected_orders,
            ambiguous_bars_count=ambiguous_bars,
        )
        if persist and self._store is not None:
            self._store.save(record)
        return record
