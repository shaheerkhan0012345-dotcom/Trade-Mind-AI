"""Persistent chronological signal tracking with MFE/MAE and conservative resolution."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from trademind.core.exceptions import PaperTradingError
from trademind.core.models import AssetClass, MarketRegime, OHLCVBar, Timeframe
from trademind.intelligence.analysis import TIMEFRAME_DURATIONS
from trademind.intelligence.signals.schemas import StructuredTradeSignal
from trademind.intelligence.strategy.schemas import TradeDecision


class SignalLifecycleStatus(StrEnum):
    GENERATED = "generated"
    VALIDATED = "validated"
    REJECTED = "rejected"
    ELIGIBLE = "eligible"
    EXECUTED_PAPER = "executed_paper"
    ENTRY_REACHED = "entry_reached"
    OPEN = "open"
    TAKE_PROFIT_REACHED = "take_profit_reached"
    STOP_LOSS_REACHED = "stop_loss_reached"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    CLOSED = "closed"


class SignalOutcome(StrEnum):
    PENDING = "pending"
    OPEN = "open"
    WIN_TP = "win_tp"
    LOSS_SL = "loss_sl"
    AMBIGUOUS_SL_TP = "ambiguous_sl_tp"
    EXPIRED_UNFILLED = "expired_unfilled"
    CLOSED_MANUAL = "closed_manual"


class SignalRecord(BaseModel):
    """Persistent record of a generated signal and its chronological resolution."""

    signal_id: str
    symbol: str
    asset_class: AssetClass
    timeframe: Timeframe
    strategy: str
    direction: TradeDecision
    generated_at: datetime
    data_source: str
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    risk_reward_ratio: float | None = None
    confidence_score: float = 0.0
    market_regime: MarketRegime = MarketRegime.UNKNOWN
    news_context: list[str] = Field(default_factory=list)
    expires_at: datetime
    outcome: SignalOutcome = SignalOutcome.PENDING
    entry_reached: bool = False
    stop_loss_reached: bool = False
    take_profit_reached: bool = False
    mfe: float = 0.0  # Maximum Favorable Excursion (price units)
    mae: float = 0.0  # Maximum Adverse Excursion (price units)
    realized_r: float | None = None
    realized_pnl: float | None = None
    resolved_at: datetime | None = None
    time_to_resolution_seconds: float | None = None
    executed_as_paper_trade: bool = False
    lifecycle_status: SignalLifecycleStatus = SignalLifecycleStatus.GENERATED
    supporting_evidence: list[str] = Field(default_factory=list)
    strategies_evaluated: list[str] = Field(default_factory=list)
    rejection_reasons: list[str] = Field(default_factory=list)
    risk_validation: str = "NOT_EVALUATED"
    execution_status: str = "NOT_SUBMITTED"


class _TrackerSnapshot(BaseModel):
    records: dict[str, SignalRecord] = Field(default_factory=dict)


class SignalTracker:
    """Tracks generated signals chronologically without look-ahead bias."""

    def __init__(self) -> None:
        self._records: dict[str, SignalRecord] = {}

    def record_signal(
        self,
        signal: StructuredTradeSignal,
        *,
        market_regime: MarketRegime = MarketRegime.UNKNOWN,
        executed_as_paper_trade: bool = False,
        strategies_evaluated: list[str] | None = None,
        rejection_reasons: list[str] | None = None,
        risk_validation: str = "NOT_EVALUATED",
        execution_status: str = "NOT_SUBMITTED",
    ) -> SignalRecord:
        is_rejected = signal.direction == TradeDecision.NO_TRADE or risk_validation == "REJECTED"
        if is_rejected:
            lifecycle = SignalLifecycleStatus.REJECTED
        elif executed_as_paper_trade:
            lifecycle = SignalLifecycleStatus.EXECUTED_PAPER
        else:
            lifecycle = SignalLifecycleStatus.ELIGIBLE

        rec = SignalRecord(
            signal_id=signal.signal_id,
            symbol=signal.asset,
            asset_class=signal.market_type,
            timeframe=signal.timeframe,
            strategy=signal.strategy_name or "none",
            direction=signal.direction,
            generated_at=signal.data_timestamp,
            data_source=signal.exchange_or_provider,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit_1,
            risk_reward_ratio=signal.risk_reward,
            confidence_score=signal.confidence_assessment.score,
            market_regime=market_regime,
            news_context=signal.supporting_news_evidence,
            supporting_evidence=list(signal.supporting_technical_evidence),
            expires_at=signal.signal_expiry,
            outcome=(SignalOutcome.EXPIRED_UNFILLED if is_rejected else SignalOutcome.PENDING),
            executed_as_paper_trade=executed_as_paper_trade and not is_rejected,
            lifecycle_status=lifecycle,
            strategies_evaluated=strategies_evaluated or [],
            rejection_reasons=rejection_reasons or [],
            risk_validation=risk_validation,
            execution_status=execution_status,
        )
        self._records[rec.signal_id] = rec
        return rec

    _TERMINAL_OUTCOMES = (
        SignalOutcome.WIN_TP,
        SignalOutcome.LOSS_SL,
        SignalOutcome.AMBIGUOUS_SL_TP,
        SignalOutcome.EXPIRED_UNFILLED,
        SignalOutcome.CLOSED_MANUAL,
    )

    def cancel_signal(self, signal_id: str, *, reason: str = "cancelled") -> SignalRecord:
        """Transition a non-terminal signal to CANCELLED."""
        rec = self._records.get(signal_id)
        if rec is None:
            raise PaperTradingError("Signal not found.", context={"signal_id": signal_id})
        if rec.outcome in self._TERMINAL_OUTCOMES:
            raise PaperTradingError(
                "Cannot cancel already-resolved signal.",
                context={"signal_id": signal_id, "outcome": rec.outcome.value},
            )
        now = datetime.now(tz=UTC)
        new_rec = rec.model_copy(
            update={
                "outcome": SignalOutcome.EXPIRED_UNFILLED,
                "lifecycle_status": SignalLifecycleStatus.CANCELLED,
                "resolved_at": now,
                "rejection_reasons": [*rec.rejection_reasons, reason],
            }
        )
        self._records[signal_id] = new_rec
        return new_rec

    def close_signal(self, signal_id: str, *, realized_pnl: float | None = None) -> SignalRecord:
        """Transition an open/executed signal to CLOSED_MANUAL."""
        rec = self._records.get(signal_id)
        if rec is None:
            raise PaperTradingError("Signal not found.", context={"signal_id": signal_id})
        if rec.outcome in self._TERMINAL_OUTCOMES:
            raise PaperTradingError(
                "Cannot close already-resolved signal.",
                context={"signal_id": signal_id, "outcome": rec.outcome.value},
            )
        now = datetime.now(tz=UTC)
        ttr = round((now - rec.generated_at).total_seconds(), 2)
        new_rec = rec.model_copy(
            update={
                "outcome": SignalOutcome.CLOSED_MANUAL,
                "lifecycle_status": SignalLifecycleStatus.CLOSED,
                "realized_pnl": realized_pnl if realized_pnl is not None else rec.realized_pnl,
                "resolved_at": now,
                "time_to_resolution_seconds": ttr,
            }
        )
        self._records[signal_id] = new_rec
        return new_rec

    def list_records(self) -> list[SignalRecord]:
        return list(self._records.values())

    def evaluate_candles(
        self,
        symbol: str,
        bars: list[OHLCVBar],
        *,
        ltf_bars: list[OHLCVBar] | None = None,
    ) -> list[SignalRecord]:
        """Evaluate open/pending signals chronologically against bars after generated_at."""
        ordered = sorted(bars, key=lambda b: b.timestamp)
        ordered_ltf = sorted(ltf_bars, key=lambda b: b.timestamp) if ltf_bars else []
        updated: list[SignalRecord] = []

        for sid, rec in list(self._records.items()):
            if rec.symbol != symbol or rec.direction == TradeDecision.NO_TRADE:
                continue
            if rec.outcome in (
                SignalOutcome.WIN_TP,
                SignalOutcome.LOSS_SL,
                SignalOutcome.AMBIGUOUS_SL_TP,
                SignalOutcome.EXPIRED_UNFILLED,
                SignalOutcome.CLOSED_MANUAL,
            ):
                continue
            if rec.entry_price is None or rec.stop_loss is None or rec.take_profit is None:
                continue

            entry = rec.entry_price
            sl = rec.stop_loss
            tp = rec.take_profit
            risk_dist = abs(entry - sl)
            entry_reached = rec.entry_reached
            sl_hit = rec.stop_loss_reached
            tp_hit = rec.take_profit_reached
            mfe = rec.mfe
            mae = rec.mae
            outcome: SignalOutcome = rec.outcome
            resolved_at: datetime | None = rec.resolved_at

            lifecycle: SignalLifecycleStatus = rec.lifecycle_status
            bar_dur = TIMEFRAME_DURATIONS.get(rec.timeframe, timedelta(hours=1))

            for bar in ordered:
                ts = (
                    bar.timestamp.astimezone(UTC)
                    if bar.timestamp.tzinfo
                    else bar.timestamp.replace(tzinfo=UTC)
                )
                if ts <= rec.generated_at:
                    continue

                if not entry_reached:
                    if ts > rec.expires_at:
                        outcome = SignalOutcome.EXPIRED_UNFILLED
                        lifecycle = SignalLifecycleStatus.EXPIRED
                        resolved_at = ts
                        break
                    if bar.low <= entry <= bar.high:
                        entry_reached = True
                        outcome = SignalOutcome.OPEN
                        lifecycle = SignalLifecycleStatus.OPEN
                    else:
                        continue

                # Track MFE/MAE once entry is reached
                if rec.direction == TradeDecision.LONG:
                    mfe = max(mfe, bar.high - entry)
                    mae = max(mae, entry - bar.low)
                    bar_sl = bar.low <= sl
                    bar_tp = bar.high >= tp
                else:
                    mfe = max(mfe, entry - bar.low)
                    mae = max(mae, bar.high - entry)
                    bar_sl = bar.high >= sl
                    bar_tp = bar.low <= tp

                if bar_sl and bar_tp:
                    # Try LTF disambiguation if lower-timeframe bars span this candle
                    ltf_resolved = False
                    if ordered_ltf:
                        bar_end = ts + bar_dur
                        for lb in ordered_ltf:
                            lts = (
                                lb.timestamp.astimezone(UTC)
                                if lb.timestamp.tzinfo
                                else lb.timestamp.replace(tzinfo=UTC)
                            )
                            if not (ts <= lts < bar_end):
                                continue
                            if rec.direction == TradeDecision.LONG:
                                l_sl = lb.low <= sl
                                l_tp = lb.high >= tp
                            else:
                                l_sl = lb.high >= sl
                                l_tp = lb.low <= tp
                            if l_sl and not l_tp:
                                sl_hit = True
                                outcome = SignalOutcome.LOSS_SL
                                lifecycle = SignalLifecycleStatus.STOP_LOSS_REACHED
                                resolved_at = lts
                                ltf_resolved = True
                                break
                            if l_tp and not l_sl:
                                tp_hit = True
                                outcome = SignalOutcome.WIN_TP
                                lifecycle = SignalLifecycleStatus.TAKE_PROFIT_REACHED
                                resolved_at = lts
                                ltf_resolved = True
                                break
                            if l_sl and l_tp:
                                break
                    if ltf_resolved:
                        break
                    # Conservative resolution when sequence inside one bar is unknown
                    sl_hit = True
                    tp_hit = True
                    outcome = SignalOutcome.AMBIGUOUS_SL_TP
                    lifecycle = SignalLifecycleStatus.STOP_LOSS_REACHED
                    resolved_at = ts
                    break
                if bar_sl:
                    sl_hit = True
                    outcome = SignalOutcome.LOSS_SL
                    lifecycle = SignalLifecycleStatus.STOP_LOSS_REACHED
                    resolved_at = ts
                    break
                if bar_tp:
                    tp_hit = True
                    outcome = SignalOutcome.WIN_TP
                    lifecycle = SignalLifecycleStatus.TAKE_PROFIT_REACHED
                    resolved_at = ts
                    break

            realized_r: float | None = rec.realized_r
            if outcome == SignalOutcome.WIN_TP and risk_dist > 0:
                realized_r = round(abs(tp - entry) / risk_dist, 4)
            elif outcome in (SignalOutcome.LOSS_SL, SignalOutcome.AMBIGUOUS_SL_TP):
                realized_r = -1.0

            ttr = (
                round((resolved_at - rec.generated_at).total_seconds(), 2)
                if resolved_at is not None
                else None
            )

            new_rec = rec.model_copy(
                update={
                    "entry_reached": entry_reached,
                    "stop_loss_reached": sl_hit,
                    "take_profit_reached": tp_hit,
                    "mfe": round(mfe, 6),
                    "mae": round(mae, 6),
                    "outcome": outcome,
                    "lifecycle_status": lifecycle,
                    "realized_r": realized_r,
                    "resolved_at": resolved_at,
                    "time_to_resolution_seconds": ttr,
                }
            )
            self._records[sid] = new_rec
            updated.append(new_rec)
        return updated

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        snap = _TrackerSnapshot(records=self._records)
        if path.exists():
            bak = path.with_suffix(f"{path.suffix}.bak")
            bak.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        tmp = path.with_suffix(f"{path.suffix}.tmp")
        tmp.write_text(snap.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: Path) -> SignalTracker:
        bak = path.with_suffix(f"{path.suffix}.bak")
        last_err: Exception | None = None
        for candidate in (path, bak):
            if not candidate.is_file():
                continue
            try:
                snap = _TrackerSnapshot.model_validate_json(candidate.read_text(encoding="utf-8"))
                tracker = cls()
                tracker._records = snap.records
                return tracker
            except (ValidationError, ValueError) as exc:
                last_err = exc
                continue
        raise PaperTradingError(
            "Failed to load signal tracker state.", context={"path": str(path)}
        ) from last_err
