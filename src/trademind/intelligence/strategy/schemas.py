"""Schemas for the Central Market Analysis & Strategy Selection Engine."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, MarketRegime, Timeframe


class TradingStyle(StrEnum):
    SCALPING = "scalping"
    INTRADAY = "intraday"
    SWING = "swing"
    POSITION = "position"


class TradeDecision(StrEnum):
    LONG = "LONG"
    SHORT = "SHORT"
    NO_TRADE = "NO_TRADE"


class AccountConstraints(BaseModel):
    """Account equity, risk limits, and execution constraints."""

    account_equity: float = Field(default=100_000.0, gt=0.0)
    max_risk_per_trade_pct: float = Field(default=1.0, gt=0.0, le=10.0)
    max_daily_loss_pct: float = Field(default=3.0, gt=0.0, le=25.0)
    min_risk_reward_ratio: float = Field(default=1.5, ge=1.0, le=20.0)
    allow_short: bool = True
    allow_delayed_data: bool = False


class AnalysisRequest(BaseModel):
    """Validated user request for the 18-step intelligence pipeline."""

    symbol: str = Field(min_length=1, max_length=32)
    market: AssetClass
    exchange: str = "unspecified"
    trading_style: TradingStyle = TradingStyle.SWING
    timeframe: Timeframe = Timeframe.H1
    higher_timeframe: Timeframe | None = None
    account: AccountConstraints = Field(default_factory=AccountConstraints)
    analysis_date: datetime


class StrategyDefinition(BaseModel):
    """Formal specification of a trading strategy and its constraints."""

    name: str
    category: str
    compatible_regimes: list[MarketRegime]
    entry_conditions: list[str]
    confirmation_rules: list[str]
    exit_conditions: list[str]
    stop_loss_methodology: str
    risk_constraints: list[str]
    known_limitations: list[str]


class StrategyEvaluationResult(BaseModel):
    """Evaluation outcome for a single candidate strategy."""

    strategy: StrategyDefinition
    eligible: bool
    fit_score: float = Field(ge=0.0, le=1.0)
    matched_conditions: list[str] = Field(default_factory=list)
    failed_conditions: list[str] = Field(default_factory=list)
    rejection_reason: str | None = None


class ScenarioAnalysis(BaseModel):
    """Bullish, bearish, and neutral scenario comparison."""

    bullish_scenario: str
    bearish_scenario: str
    neutral_scenario: str


class RiskCalculation(BaseModel):
    """Pre-trade risk calculation for the candidate direction."""

    max_risk_dollars: float = Field(ge=0.0)
    suggested_entry: float | None = None
    suggested_stop_loss: float | None = None
    suggested_take_profit: float | None = None
    estimated_risk_reward: float | None = None
    estimated_position_units: float | None = None
    risk_notes: list[str] = Field(default_factory=list)


class ReasoningBreakdown(BaseModel):
    """Strict epistemic separation of facts, math, interpretation, hypotheses, and setups."""

    observed_facts: list[str] = Field(default_factory=list)
    calculated_values: list[str] = Field(default_factory=list)
    analytical_interpretations: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


class DecisionReport(BaseModel):
    """Complete output of the 18-step AI Market Analysis & Strategy Selection Engine."""

    request: AnalysisRequest
    decision: TradeDecision
    market_regime: MarketRegime
    preferred_strategy: str | None = None
    strategy_evaluations: list[StrategyEvaluationResult] = Field(default_factory=list)
    scenarios: ScenarioAnalysis
    evidence: list[str] = Field(default_factory=list)
    contradictory_evidence: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    no_trade_conditions: list[str] = Field(default_factory=list)
    risk_assessment: RiskCalculation
    reasoning: ReasoningBreakdown
    disclaimer: str = (
        "Analytical output is probabilistic and does not guarantee performance or profitability."
    )
