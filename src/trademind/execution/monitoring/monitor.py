"""Active position monitoring, SL/TP/invalidation alerts, PnL, and risk exposure."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from trademind.core.models import OrderSide, Position


class AlertSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class TradeAlert(BaseModel):
    symbol: str
    alert_type: str  # stop_loss_near|stop_loss_hit|take_profit_hit|setup_invalidated|daily_loss
    severity: AlertSeverity
    message: str
    triggered_at: datetime


class TradeMonitoringReport(BaseModel):
    checked_at: datetime
    open_positions_count: int
    total_notional_exposure: float
    total_unrealized_pnl: float
    daily_pnl: float
    alerts: list[TradeAlert] = Field(default_factory=list)


class TradeMonitorService:
    """Monitors open positions, emits SL/TP/invalidation alerts, and implements TradeMonitor."""

    def __init__(
        self,
        *,
        daily_loss_limit: float = -3000.0,
        near_stop_threshold_pct: float = 0.5,
    ) -> None:
        self._daily_loss_limit = daily_loss_limit
        self._near_stop_pct = near_stop_threshold_pct
        self._positions: list[Position] = []
        self._daily_realized_pnl: float = 0.0

    def sync_positions(self, positions: list[Position], *, daily_realized_pnl: float = 0.0) -> None:
        self._positions = list(positions)
        self._daily_realized_pnl = daily_realized_pnl

    def list_open_positions(self) -> list[Position]:
        """TradeMonitor Protocol implementation."""
        return list(self._positions)

    def evaluate_positions(
        self, *, invalidated_symbols: set[str] | None = None
    ) -> TradeMonitoringReport:
        now = datetime.now(tz=UTC)
        alerts: list[TradeAlert] = []
        total_notional = 0.0
        total_unrealized = 0.0
        inv = invalidated_symbols or set()

        for pos in self._positions:
            mark = pos.current_price or pos.entry_price
            total_notional += mark * pos.quantity
            total_unrealized += pos.unrealized_pnl

            if pos.symbol in inv:
                alerts.append(
                    TradeAlert(
                        symbol=pos.symbol,
                        alert_type="setup_invalidated",
                        severity=AlertSeverity.CRITICAL,
                        message=f"Setup invalidated for {pos.symbol}; review immediate exit.",
                        triggered_at=now,
                    )
                )

            if pos.stop_loss is not None:
                hit = (
                    (mark <= pos.stop_loss)
                    if pos.side == OrderSide.BUY
                    else (mark >= pos.stop_loss)
                )
                dist_pct = abs(mark - pos.stop_loss) / mark * 100.0
                if hit:
                    alerts.append(
                        TradeAlert(
                            symbol=pos.symbol,
                            alert_type="stop_loss_hit",
                            severity=AlertSeverity.CRITICAL,
                            message=(
                                f"{pos.symbol} price {mark} breached stop-loss {pos.stop_loss}."
                            ),
                            triggered_at=now,
                        )
                    )
                elif dist_pct <= self._near_stop_pct:
                    alerts.append(
                        TradeAlert(
                            symbol=pos.symbol,
                            alert_type="stop_loss_near",
                            severity=AlertSeverity.WARNING,
                            message=(
                                f"{pos.symbol} within {dist_pct:.2f}% of stop-loss {pos.stop_loss}."
                            ),
                            triggered_at=now,
                        )
                    )

            if pos.take_profit is not None:
                tp_hit = (
                    (mark >= pos.take_profit)
                    if pos.side == OrderSide.BUY
                    else (mark <= pos.take_profit)
                )
                if tp_hit:
                    alerts.append(
                        TradeAlert(
                            symbol=pos.symbol,
                            alert_type="take_profit_hit",
                            severity=AlertSeverity.INFO,
                            message=f"{pos.symbol} reached take-profit {pos.take_profit}.",
                            triggered_at=now,
                        )
                    )

        daily_total = round(self._daily_realized_pnl + total_unrealized, 2)
        if daily_total <= self._daily_loss_limit:
            alerts.append(
                TradeAlert(
                    symbol="PORTFOLIO",
                    alert_type="daily_loss",
                    severity=AlertSeverity.CRITICAL,
                    message=(
                        f"Daily PnL ({daily_total:.2f}) breached limit "
                        f"({self._daily_loss_limit:.2f})."
                    ),
                    triggered_at=now,
                )
            )

        return TradeMonitoringReport(
            checked_at=now,
            open_positions_count=len(self._positions),
            total_notional_exposure=round(total_notional, 2),
            total_unrealized_pnl=round(total_unrealized, 2),
            daily_pnl=daily_total,
            alerts=alerts,
        )

    def check_health(self) -> dict[str, object]:
        """TradeMonitor Protocol implementation."""
        rep = self.evaluate_positions()
        return {
            "healthy": not any(a.severity == AlertSeverity.CRITICAL for a in rep.alerts),
            "open_positions": rep.open_positions_count,
            "daily_pnl": rep.daily_pnl,
            "alerts_count": len(rep.alerts),
        }
