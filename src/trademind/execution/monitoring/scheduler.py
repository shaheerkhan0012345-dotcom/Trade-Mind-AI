"""Reliable multi-instrument monitoring scheduler, provider health, and operational reports."""

from __future__ import annotations

import os
import threading
import time
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.config import Settings
from trademind.core.exceptions import ConfigurationError, MarketDataError
from trademind.core.logging import get_logger
from trademind.core.models import AssetClass, EconomicEvent, Timeframe
from trademind.execution.monitoring.monitor import TradeMonitorService
from trademind.execution.monitoring.runner import (
    MonitorCycleSummary,
    PaperTradingMonitorRunner,
)
from trademind.execution.tracking.analytics import (
    PaperPerformanceReport,
    PerformanceAnalyticsEngine,
)
from trademind.intelligence.calendar.store import CalendarStore
from trademind.intelligence.market_data.symbols import map_symbol_for_provider
from trademind.intelligence.news.schemas import RawNewsArticle
from trademind.intelligence.news.store import NewsStore

logger = get_logger("execution.monitoring.scheduler")


class ProviderHealthStatus(StrEnum):
    NOT_CONFIGURED = "NOT_CONFIGURED"
    CONNECTED = "CONNECTED"
    DEGRADED = "DEGRADED"
    DISCONNECTED = "DISCONNECTED"


class ProviderHealthState(BaseModel):
    provider: str
    status: ProviderHealthStatus = ProviderHealthStatus.NOT_CONFIGURED
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_latency_ms: float | None = None
    rate_limit_events: int = 0
    consecutive_failures: int = 0
    missing_credentials: bool = False
    capabilities: list[str] = Field(default_factory=list)
    last_error: str | None = None


class _ProviderHealthSnapshot(BaseModel):
    providers: dict[str, ProviderHealthState] = Field(default_factory=dict)


class ProviderHealthTracker:
    """Tracks and persists provider health, latency, rate-limits, and failures."""

    def __init__(self, path: str | Path = "data/provider_health.json") -> None:
        self._path = Path(path)
        self._states: dict[str, ProviderHealthState] = {}
        if self._path.is_file():
            try:
                snap = _ProviderHealthSnapshot.model_validate_json(
                    self._path.read_text(encoding="utf-8")
                )
                self._states = snap.providers
            except Exception as exc:
                logger.warning("Failed to load provider health state (%s): %s", self._path, exc)

    def record_success(
        self,
        provider: str,
        *,
        latency_ms: float | None = None,
        capabilities: list[str] | None = None,
    ) -> ProviderHealthState:
        now = datetime.now(tz=UTC)
        cur = self._states.get(provider, ProviderHealthState(provider=provider))
        updated = cur.model_copy(
            update={
                "status": ProviderHealthStatus.CONNECTED,
                "last_success_at": now,
                "last_latency_ms": round(latency_ms, 2)
                if latency_ms is not None
                else cur.last_latency_ms,
                "consecutive_failures": 0,
                "missing_credentials": False,
                "capabilities": capabilities or cur.capabilities,
                "last_error": None,
            }
        )
        self._states[provider] = updated
        return updated

    def record_failure(
        self,
        provider: str,
        *,
        error: str,
        rate_limited: bool = False,
        missing_credentials: bool = False,
        capabilities: list[str] | None = None,
    ) -> ProviderHealthState:
        now = datetime.now(tz=UTC)
        cur = self._states.get(provider, ProviderHealthState(provider=provider))
        failures = cur.consecutive_failures + 1
        if missing_credentials:
            status = ProviderHealthStatus.NOT_CONFIGURED
        elif failures >= 3:
            status = ProviderHealthStatus.DISCONNECTED
        else:
            status = ProviderHealthStatus.DEGRADED
        updated = cur.model_copy(
            update={
                "status": status,
                "last_failure_at": now,
                "rate_limit_events": cur.rate_limit_events + (1 if rate_limited else 0),
                "consecutive_failures": failures,
                "missing_credentials": missing_credentials,
                "capabilities": capabilities or cur.capabilities,
                "last_error": error,
            }
        )
        self._states[provider] = updated
        return updated

    def list_states(self) -> list[ProviderHealthState]:
        return list(self._states.values())

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        snap = _ProviderHealthSnapshot(providers=self._states)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(snap.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, self._path)


class WatchlistItem(BaseModel):
    """Validated instrument watchlist entry for multi-instrument scheduling."""

    symbol: str
    asset_class: AssetClass
    timeframes: list[Timeframe] = Field(default_factory=lambda: [Timeframe.H1])
    provider: str = "binance"
    enabled_strategies: list[str] = Field(default_factory=list)
    analysis_interval_seconds: int = Field(default=60, ge=1)
    risk_per_trade_pct: float | None = Field(default=None, gt=0.0, le=10.0)

    def validate_compatibility(self) -> str:
        """Validate symbol and provider compatibility before scheduling."""
        try:
            return map_symbol_for_provider(
                self.symbol, asset_class=self.asset_class, provider=self.provider
            )
        except MarketDataError as exc:
            raise ConfigurationError(
                f"Incompatible watchlist entry {self.symbol} on {self.provider}: {exc.message}",
                context=exc.context,
            ) from exc


class SchedulerState(BaseModel):
    status: str = "stopped"  # stopped | running | stopping | error
    started_at: datetime | None = None
    last_cycle_at: datetime | None = None
    last_cycle_duration_seconds: float = 0.0
    cycles_completed: int = 0
    consecutive_errors: int = 0
    last_error: str | None = None
    stop_requested: bool = False
    pid: int | None = None


class OperationalReport(BaseModel):
    """Comprehensive 6-section operational report."""

    generated_at: datetime
    market_data: dict[str, Any] = Field(default_factory=dict)
    news_and_calendar: dict[str, Any] = Field(default_factory=dict)
    intelligence: dict[str, Any] = Field(default_factory=dict)
    paper_execution: dict[str, Any] = Field(default_factory=dict)
    performance: PaperPerformanceReport
    system_health: dict[str, Any] = Field(default_factory=dict)


class MonitoringScheduler:
    """Non-overlapping scheduler orchestrating market data, news, intelligence, and paper ops."""

    def __init__(
        self,
        *,
        market_adapter: Any,
        settings: Settings,
        news_fetcher: Any | None = None,
        calendar_fetcher: Any | None = None,
    ) -> None:
        self._settings = settings
        self._state_dir = Path(settings.monitoring.state_dir)
        self._state_path = self._state_dir / "scheduler_state.json"
        self._report_path = self._state_dir / "operational_report.json"
        self._health = ProviderHealthTracker(self._state_dir / "provider_health.json")
        self._runner = PaperTradingMonitorRunner(market_adapter=market_adapter, settings=settings)
        self._trade_monitor = TradeMonitorService()
        self._analytics = PerformanceAnalyticsEngine()
        self._news_fetcher = news_fetcher
        self._calendar_fetcher = calendar_fetcher
        self._cycle_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._state = self._load_state()

    def _load_state(self) -> SchedulerState:
        if self._state_path.is_file():
            try:
                return SchedulerState.model_validate_json(
                    self._state_path.read_text(encoding="utf-8")
                )
            except Exception as exc:
                logger.warning("Corrupted scheduler state; preserving error note: %s", exc)
                return SchedulerState(status="error", last_error=f"Corrupted state: {exc}")
        return SchedulerState()

    def _save_state(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_suffix(".json.tmp")
        tmp.write_text(self._state.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, self._state_path)

    @classmethod
    def request_stop(cls, state_dir: str | Path = "data") -> SchedulerState:
        """Signal any running foreground scheduler to stop gracefully."""
        path = Path(state_dir) / "scheduler_state.json"
        state = (
            SchedulerState.model_validate_json(path.read_text(encoding="utf-8"))
            if path.is_file()
            else SchedulerState()
        )
        state = state.model_copy(update={"stop_requested": True, "status": "stopping"})
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(state.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, path)
        return state

    @classmethod
    def load_status(cls, state_dir: str | Path = "data") -> SchedulerState:
        path = Path(state_dir) / "scheduler_state.json"
        if not path.is_file():
            return SchedulerState()
        return SchedulerState.model_validate_json(path.read_text(encoding="utf-8"))

    def run_cycle(
        self,
        watchlist: list[WatchlistItem],
        *,
        now: datetime | None = None,
    ) -> OperationalReport:
        """Execute one non-overlapping monitoring, analysis, paper, and reporting cycle."""
        if not self._cycle_lock.acquire(blocking=False):
            raise ConfigurationError("Overlapping monitoring cycle prevented by scheduler lock.")

        t0 = time.monotonic()
        ref_now = now.astimezone(UTC) if now else datetime.now(tz=UTC)
        provider_name = getattr(self._runner._adapter, "provider_name", "unknown")
        news_errors: list[str] = []
        cal_errors: list[str] = []
        raw_news: list[RawNewsArticle] | None = None
        cal_events: list[EconomicEvent] | None = None

        try:
            for item in watchlist:
                item.validate_compatibility()

            if self._news_fetcher is not None:
                try:
                    raw_news = self._news_fetcher()
                    self._health.record_success("news_feed")
                except Exception as exc:
                    news_errors.append(str(exc))
                    self._health.record_failure("news_feed", error=str(exc))
                    logger.warning("News provider failure during cycle: %s", exc)

            if self._calendar_fetcher is not None:
                try:
                    cal_events = self._calendar_fetcher()
                    self._health.record_success("calendar_feed")
                except Exception as exc:
                    cal_errors.append(str(exc))
                    self._health.record_failure("calendar_feed", error=str(exc))
                    logger.warning("Calendar provider failure during cycle: %s", exc)

            instruments = [
                (item.symbol, item.asset_class, tf) for item in watchlist for tf in item.timeframes
            ]
            cycle_summary: MonitorCycleSummary = self._runner.run_once(
                instruments,
                now=ref_now,
                raw_news=raw_news,
                calendar_events=cal_events,
            )

            latency_ms = (time.monotonic() - t0) * 1000.0
            if cycle_summary.errors:
                self._health.record_failure(
                    provider_name, error="; ".join(cycle_summary.errors[:3])
                )
            else:
                self._health.record_success(provider_name, latency_ms=latency_ms)
            self._health.save()

            p_rep = self._runner.paper.portfolio_report()
            self._trade_monitor.sync_positions(
                p_rep.open_positions, daily_realized_pnl=p_rep.realized_pnl
            )
            monitor_rep = self._trade_monitor.evaluate_positions()

            perf_rep = self._analytics.analyze_paper_performance(
                signals=self._runner.tracker.list_records(),
                paper_trades=p_rep.trade_history,
                order_history=p_rep.order_history,
                initial_balance=p_rep.initial_balance,
                max_drawdown_pct=p_rep.max_drawdown_pct,
            )

            duration = round(time.monotonic() - t0, 4)
            disk_stop = self._load_state().stop_requested
            self._state = self._state.model_copy(
                update={
                    "last_cycle_at": ref_now,
                    "last_cycle_duration_seconds": duration,
                    "cycles_completed": self._state.cycles_completed + 1,
                    "consecutive_errors": 0
                    if not cycle_summary.errors
                    else self._state.consecutive_errors + 1,
                    "last_error": cycle_summary.errors[-1] if cycle_summary.errors else None,
                    "stop_requested": self._state.stop_requested or disk_stop,
                }
            )
            self._save_state()

            stored_news_count = (
                len(NewsStore(self._state_dir / "news_store.json").load_all())
                if (self._state_dir / "news_store.json").is_file()
                else 0
            )
            stored_cal_count = (
                len(CalendarStore(self._state_dir / "calendar_store.json").load_all())
                if (self._state_dir / "calendar_store.json").is_file()
                else 0
            )

            all_strats = sorted(
                {s for d in cycle_summary.diagnostics for s in d.strategies_evaluated}
            )
            eligible_strats = sorted(
                {
                    r.strategy
                    for d in cycle_summary.diagnostics
                    for r in d.strategy_results
                    if r.eligible
                }
            )
            rejected_strats = [s for s in all_strats if s not in eligible_strats]

            report = OperationalReport(
                generated_at=ref_now,
                market_data={
                    "instruments_checked": cycle_summary.instruments_checked,
                    "providers_used": [provider_name],
                    "data_quality": [d.data_quality for d in cycle_summary.diagnostics],
                    "timeframes_analyzed": [
                        d.timeframes_analyzed for d in cycle_summary.diagnostics
                    ],
                    "validation_warnings": cycle_summary.errors,
                },
                news_and_calendar={
                    "articles_retrieved": len(raw_news)
                    if raw_news is not None
                    else stored_news_count,
                    "relevant_articles": sum(
                        len(d.news_considered) for d in cycle_summary.diagnostics
                    ),
                    "event_counts": len(cal_events) if cal_events is not None else stored_cal_count,
                    "high_impact_events": sum(
                        len(d.economic_events_considered) for d in cycle_summary.diagnostics
                    ),
                    "provider_failures": news_errors + cal_errors,
                },
                intelligence={
                    "strategies_evaluated": all_strats,
                    "eligible_strategies": eligible_strats,
                    "rejected_strategies": rejected_strats,
                    "signals_generated": cycle_summary.signals_generated,
                    "no_trade_explanations": [
                        {d.symbol: d.rejection_reasons}
                        for d in cycle_summary.diagnostics
                        if d.direction == "NO_TRADE"
                    ],
                },
                paper_execution={
                    "orders_submitted": len(p_rep.order_history),
                    "orders_filled": sum(
                        1
                        for o in p_rep.order_history
                        if o.status.value in ("filled", "partially_filled")
                    ),
                    "orders_rejected": sum(
                        1 for o in p_rep.order_history if o.status.value == "rejected"
                    ),
                    "open_positions": p_rep.open_positions_count,
                    "closed_positions": p_rep.closed_trades_count,
                    "fees": p_rep.total_fees_paid,
                    "slippage": perf_rep.total_slippage_cost,
                    "account_equity": p_rep.total_equity,
                    "alerts": [a.model_dump(mode="json") for a in monitor_rep.alerts],
                },
                performance=perf_rep,
                system_health={
                    "providers": [s.model_dump(mode="json") for s in self._health.list_states()],
                    "scheduler_status": self._state.model_dump(mode="json"),
                    "cycle_duration_seconds": duration,
                    "errors": cycle_summary.errors + news_errors + cal_errors,
                },
            )
            self._report_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_rep = self._report_path.with_suffix(".json.tmp")
            tmp_rep.write_text(report.model_dump_json(indent=2), encoding="utf-8")
            os.replace(tmp_rep, self._report_path)
            return report
        finally:
            self._cycle_lock.release()

    def run_forever(
        self,
        watchlist: list[WatchlistItem],
        *,
        interval_seconds: int | None = None,
        max_cycles: int | None = None,
        now: datetime | None = None,
    ) -> list[OperationalReport]:
        """Run bounded or continuous monitoring cycles until stopped or max_cycles reached."""
        self._stop_event.clear()
        self._state = self._state.model_copy(
            update={
                "status": "running",
                "started_at": datetime.now(tz=UTC),
                "stop_requested": False,
                "pid": os.getpid(),
            }
        )
        self._save_state()

        reports: list[OperationalReport] = []
        cycles = 0
        interval = interval_seconds or self._settings.monitoring.poll_interval_seconds
        try:
            while not self._stop_event.is_set():
                # Check external stop request from CLI
                disk_state = self._load_state()
                if disk_state.stop_requested:
                    break
                reports.append(self.run_cycle(watchlist, now=now))
                cycles += 1
                if max_cycles is not None and cycles >= max_cycles:
                    break
                self._stop_event.wait(timeout=interval)
        finally:
            self._state = self._state.model_copy(
                update={"status": "stopped", "stop_requested": False, "pid": None}
            )
            self._save_state()
            self._runner.persist()
        return reports


class OperationalHealthSummary(BaseModel):
    """Structured operational health summary (strictly separate from trade signals)."""

    generated_at: datetime
    provider_statuses: list[ProviderHealthState] = Field(default_factory=list)
    unconfigured_providers: list[str] = Field(default_factory=list)
    degraded_or_open_circuits: list[str] = Field(default_factory=list)
    data_freshness: dict[str, str] = Field(default_factory=dict)
    scheduler_status: str = "stopped"
    pending_proposals_count: int = 0
    pending_orders_count: int = 0
    reconciliation_status: str = "idle"
    recent_failures: list[str] = Field(default_factory=list)


def build_operational_health_summary(
    *,
    health_tracker: ProviderHealthTracker,
    scheduler_status: str = "stopped",
    pending_proposals_count: int = 0,
    pending_orders_count: int = 0,
    reconciliation_status: str = "idle",
    data_freshness: dict[str, str] | None = None,
    open_circuits: list[str] | None = None,
) -> OperationalHealthSummary:
    """Build a structured operational health report without generating trade advice."""
    states = health_tracker.list_states()
    unconf = [s.provider for s in states if s.status == ProviderHealthStatus.NOT_CONFIGURED]
    failures = [
        f"{s.provider}: {s.last_error}"
        for s in states
        if s.last_error and s.status != ProviderHealthStatus.CONNECTED
    ]
    return OperationalHealthSummary(
        generated_at=datetime.now(tz=UTC),
        provider_statuses=states,
        unconfigured_providers=unconf,
        degraded_or_open_circuits=list(open_circuits or []),
        data_freshness=dict(data_freshness or {}),
        scheduler_status=scheduler_status,
        pending_proposals_count=pending_proposals_count,
        pending_orders_count=pending_orders_count,
        reconciliation_status=reconciliation_status,
        recent_failures=failures,
    )
