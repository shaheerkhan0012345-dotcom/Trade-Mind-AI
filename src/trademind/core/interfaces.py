"""Protocol interfaces defining contracts between the three layers."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from trademind.core.models import (
    EconomicEvent,
    IndicatorResult,
    MarketAnalysis,
    NewsItem,
    OHLCVBar,
    OrderRequest,
    OrderResult,
    Position,
    Timeframe,
    TradeSignal,
)


@runtime_checkable
class KnowledgeRepository(Protocol):
    """Layer 1 contract: discover and load knowledge modules and rules."""

    def list_modules(self) -> list[str]: ...

    def load_module(self, module_id: str) -> str: ...

    def list_rules(self) -> list[str]: ...

    def load_rule(self, rule_name: str) -> str: ...


@runtime_checkable
class MarketDataProvider(Protocol):
    """Layer 2 contract: market data ingestion."""

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: Timeframe,
        limit: int = 100,
    ) -> list[OHLCVBar]: ...


@runtime_checkable
class NewsProvider(Protocol):
    """Layer 2 contract: financial news ingestion."""

    def fetch_news(
        self,
        symbols: list[str] | None = None,
        limit: int = 20,
    ) -> list[NewsItem]: ...


@runtime_checkable
class CalendarProvider(Protocol):
    """Layer 2 contract: economic calendar ingestion."""

    def fetch_events(
        self,
        start: datetime,
        end: datetime,
    ) -> list[EconomicEvent]: ...


@runtime_checkable
class IndicatorCalculator(Protocol):
    """Layer 2 contract: technical indicator computation."""

    def compute(
        self,
        bars: list[OHLCVBar],
        params: dict[str, float | int] | None = None,
    ) -> IndicatorResult: ...


@runtime_checkable
class MarketAnalyzer(Protocol):
    """Layer 2 contract: synthesize market regime and key levels."""

    def analyze(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars: list[OHLCVBar],
        indicators: list[IndicatorResult] | None = None,
    ) -> MarketAnalysis: ...


@runtime_checkable
class StrategySelector(Protocol):
    """Layer 2 contract: select candidate strategy names for a market regime."""

    def select_strategies(self, analysis: MarketAnalysis) -> list[str]: ...


@runtime_checkable
class SignalGenerator(Protocol):
    """Layer 2 contract: generate validated trade signals."""

    def generate(
        self,
        analysis: MarketAnalysis,
        bars: list[OHLCVBar],
        strategy_name: str,
    ) -> TradeSignal | None: ...


@runtime_checkable
class BrokerAdapter(Protocol):
    """Layer 3 contract: broker/exchange connectivity."""

    def submit_order(self, order: OrderRequest) -> OrderResult: ...

    def cancel_order(self, order_id: str) -> OrderResult: ...

    def get_positions(self) -> list[Position]: ...


@runtime_checkable
class ExecutionEngine(Protocol):
    """Layer 3 contract: paper or authorized live execution engine."""

    def execute_signal(self, signal: TradeSignal, quantity: float) -> OrderResult: ...

    def close_position(self, symbol: str) -> OrderResult: ...


@runtime_checkable
class TradeMonitor(Protocol):
    """Layer 3 contract: position and PnL monitoring."""

    def list_open_positions(self) -> list[Position]: ...

    def check_health(self) -> dict[str, object]: ...
