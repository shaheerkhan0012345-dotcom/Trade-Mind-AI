"""Conversational AI skill intent router and 11-section structured response contract."""

from __future__ import annotations

import contextlib
import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.exceptions import MarketDataError, TradeMindError
from trademind.core.models import AssetClass, Timeframe
from trademind.intelligence.market_data.resolver import (
    ResolvedMarketRequest,
    resolve_conversational_request,
)
from trademind.intelligence.signals.schemas import StructuredTradeSignal
from trademind.intelligence.strategy.schemas import DecisionReport


class ConversationalIntent(StrEnum):
    ANALYZE_INSTRUMENT = "analyze_instrument"
    COMPARE_INSTRUMENTS = "compare_instruments"
    SCAN_MARKET = "scan_market"
    EXPLAIN_LATEST_SIGNAL = "explain_latest_signal"
    SHOW_PAPER_POSITIONS = "show_paper_positions"
    EXPLAIN_TRADE_RISK = "explain_trade_risk"
    REVIEW_PENDING_SIGNALS = "review_pending_signals"
    REVIEW_SIGNAL = "review_signal"
    APPROVE_SIGNAL = "approve_signal"
    REJECT_SIGNAL = "reject_signal"
    CANCEL_SIGNAL = "cancel_signal"
    VIEW_APPROVAL_HISTORY = "view_approval_history"
    SHOW_SIGNAL_HISTORY = "show_signal_history"
    SHOW_RECENT_APPROVALS = "show_recent_approvals"
    SHOW_REJECTED_SIGNALS = "show_rejected_signals"
    SHOW_EXPIRED_PROPOSALS = "show_expired_proposals"
    SHOW_EXECUTION_HISTORY = "show_execution_history"
    SANDBOX_ACCOUNT = "sandbox_account"
    SANDBOX_POSITIONS = "sandbox_positions"
    SANDBOX_LAST_ORDER = "sandbox_last_order"
    SANDBOX_CANCEL_ORDER = "sandbox_cancel_order"
    CLARIFICATION_NEEDED = "clarification_needed"


class ParsedSkillRequest(BaseModel):
    """Structured extraction from a natural-language user trading request."""

    raw_query: str
    intent: ConversationalIntent
    market_category: AssetClass | None = None
    instruments: list[str] = Field(default_factory=list)
    timeframe: Timeframe | None = None
    needs_clarification: bool = False
    clarification_question: str | None = None
    live_authorization_inferred: bool = False
    explicit_approval: bool = False
    target_signal_id: str | None = None
    requested_execution_mode: str = "paper"
    resolved_requests: list[ResolvedMarketRequest] = Field(default_factory=list)


class SkillAnalysisResponse(BaseModel):
    """Mandatory 11-section structured trading analysis response."""

    market_and_instrument: dict[str, Any]
    data_timestamp_and_freshness: dict[str, Any]
    market_condition: str
    relevant_technical_evidence: list[str] = Field(default_factory=list)
    news_and_event_context: list[str] = Field(default_factory=list)
    strategy_evaluations: list[dict[str, Any]] = Field(default_factory=list)
    signal: str
    entry_and_invalidation: dict[str, Any]
    stop_loss_and_targets: dict[str, Any]
    position_sizing_and_risk: dict[str, Any]
    reasons_and_limitations: list[str] = Field(default_factory=list)


def _detect_market_category(low: str) -> AssetClass | None:
    if any(w in low for w in ("forex", "fx", "currency", "currencies")):
        return AssetClass.FOREX
    if any(w in low for w in ("crypto", "cryptocurrency", "altcoin")):
        return AssetClass.CRYPTO
    if any(w in low for w in ("stock", "stocks", "equity", "equities")):
        return AssetClass.EQUITY
    if any(w in low for w in ("index", "indices")):
        return AssetClass.INDEX
    if any(w in low for w in ("commodity", "commodities", "metals", "energy")):
        return AssetClass.COMMODITY
    return None


def parse_conversational_intent(query: str) -> ParsedSkillRequest:
    """Parse a conversational trading request without guessing ambiguous instruments."""
    cleaned = query.strip()
    if not cleaned:
        return ParsedSkillRequest(
            raw_query=query,
            intent=ConversationalIntent.CLARIFICATION_NEEDED,
            needs_clarification=True,
            clarification_question="Please specify an instrument, market, or portfolio question.",
        )

    low = cleaned.lower()

    # 0. Explicit signal review / approval / rejection / cancellation / history
    m_review = re.search(
        r"\breview\s+(?:signal\s+)?(SIG-[A-Za-z0-9_-]+|[A-Za-z0-9_-]*-[A-Za-z0-9_-]+)\b",
        cleaned,
        flags=re.I,
    )
    if not m_review:
        m_review = re.search(r"\breview\s+signal\s+([A-Za-z0-9_-]+)\b", cleaned, flags=re.I)
    if m_review:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.REVIEW_SIGNAL,
            target_signal_id=m_review.group(1),
        )

    m_why_rej = re.search(
        r"\bwhy\s+(?:was|is)\s+(?:signal\s+)?(SIG-[A-Za-z0-9_-]+|[A-Za-z0-9_-]*-[A-Za-z0-9_-]+)\s+rejected\b",
        cleaned,
        flags=re.I,
    )
    if m_why_rej:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.REVIEW_SIGNAL,
            target_signal_id=m_why_rej.group(1),
        )

    if "last approved signal" in low:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SHOW_RECENT_APPROVALS,
        )

    if any(p in low for p in ("pending signal", "review signal", "signals pending")):
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.REVIEW_PENDING_SIGNALS,
        )

    m_status_sig = re.search(
        r"\bstatus\s+(?:of\s+)?(?:signal\s+)?(SIG-[A-Za-z0-9_-]+|[A-Za-z0-9_-]*-[A-Za-z0-9_-]+)\b",
        cleaned,
        flags=re.I,
    )
    if m_status_sig:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.REVIEW_SIGNAL,
            target_signal_id=m_status_sig.group(1),
        )

    if "recent approval" in low:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SHOW_RECENT_APPROVALS,
        )

    if "rejected signal" in low:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SHOW_REJECTED_SIGNALS,
        )

    if "expired proposal" in low or "expired signal" in low:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SHOW_EXPIRED_PROPOSALS,
        )

    if "execution history" in low:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SHOW_EXECUTION_HISTORY,
        )

    if "signal history" in low:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SHOW_SIGNAL_HISTORY,
        )

    if "approval history" in low:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.VIEW_APPROVAL_HISTORY,
        )

    if "sandbox account" in low:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SANDBOX_ACCOUNT,
        )

    if "sandbox" in low and "position" in low:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SANDBOX_POSITIONS,
        )

    if "last order" in low or ("status" in low and "order" in low):
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SANDBOX_LAST_ORDER,
        )

    if "cancel" in low and "order" in low:
        m_ord = re.search(r"\border\s+([A-Za-z0-9_-]+)\b", cleaned, flags=re.I)
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SANDBOX_CANCEL_ORDER,
            target_signal_id=m_ord.group(1) if m_ord else None,
        )

    m_approve = re.search(
        r"\bapprove\s+(?:signal\s+)?(SIG-[A-Za-z0-9_-]+|[A-Za-z0-9_-]*-[A-Za-z0-9_-]+)\b",
        cleaned,
        flags=re.I,
    )
    if not m_approve:
        m_approve = re.search(r"\bapprove\s+signal\s+([A-Za-z0-9_-]+)\b", cleaned, flags=re.I)
    if m_approve:
        req_mode = (
            "sandbox" if "sandbox" in low else ("live" if re.search(r"\blive\b", low) else "paper")
        )
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.APPROVE_SIGNAL,
            explicit_approval=True,
            target_signal_id=m_approve.group(1),
            requested_execution_mode=req_mode,
        )

    m_reject = re.search(
        r"\breject\s+(?:signal\s+)?(SIG-[A-Za-z0-9_-]+|[A-Za-z0-9_-]*-[A-Za-z0-9_-]+)\b",
        cleaned,
        flags=re.I,
    )
    if not m_reject:
        m_reject = re.search(r"\breject\s+signal\s+([A-Za-z0-9_-]+)\b", cleaned, flags=re.I)
    if m_reject:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.REJECT_SIGNAL,
            target_signal_id=m_reject.group(1),
        )

    m_cancel = re.search(
        r"\bcancel\s+(?:signal\s+)?(SIG-[A-Za-z0-9_-]+|[A-Za-z0-9_-]*-[A-Za-z0-9_-]+)\b",
        cleaned,
        flags=re.I,
    )
    if not m_cancel:
        m_cancel = re.search(r"\bcancel\s+signal\s+([A-Za-z0-9_-]+)\b", cleaned, flags=re.I)
    if m_cancel:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.CANCEL_SIGNAL,
            target_signal_id=m_cancel.group(1),
        )

    # 1. Portfolio / positions
    if any(
        p in low
        for p in (
            "paper position",
            "paper-trading position",
            "paper trading position",
            "open position",
            "current position",
            "portfolio",
        )
    ):
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.SHOW_PAPER_POSITIONS,
        )

    m_explain_sig = re.search(r"\bexplain\s+signal\s+([A-Za-z0-9_-]+)\b", cleaned, flags=re.I)
    if m_explain_sig:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.EXPLAIN_LATEST_SIGNAL,
            target_signal_id=m_explain_sig.group(1),
        )
    if (
        "latest signal" in low
        or "latest trading signal" in low
        or "no_trade" in low
        or "no trade" in low
        or "signal" in low
    ) and any(w in low for w in ("why", "explain", "reason")):
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.EXPLAIN_LATEST_SIGNAL,
        )

    # 3. Trade risk explanation
    if "risk" in low and (
        any(w in low for w in ("proposed trade", "this trade", "explain"))
        or re.search(r"\b(?:SIG-[A-Za-z0-9_-]+|[A-Za-z0-9_-]*-[A-Za-z0-9_-]+)\b", cleaned)
    ):
        m_risk_sig = re.search(r"\b(SIG-[A-Za-z0-9_-]+|[A-Za-z0-9_-]*-[A-Za-z0-9_-]+)\b", cleaned)
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.EXPLAIN_TRADE_RISK,
            target_signal_id=m_risk_sig.group(1) if m_risk_sig else None,
        )

    # 4. Compare instruments (e.g. "Compare BTC and ETH")
    if "compare" in low:
        parts = re.split(r"\b(?:and|vs|versus|,)\b", cleaned, flags=re.I)
        resolved_list: list[ResolvedMarketRequest] = []
        for part in parts:
            sub = re.sub(r"\bcompare\b", "", part, flags=re.I).strip()
            if not sub:
                continue
            tok = sub.upper().strip(" .?!")
            if tok in ("BTC", "ETH", "SOL", "XRP", "BNB", "ADA", "DOGE"):
                resolved_list.append(resolve_conversational_request(f"{tok}USDT"))
                continue
            with contextlib.suppress(MarketDataError):
                resolved_list.append(resolve_conversational_request(sub))
        if len(resolved_list) >= 2:
            return ParsedSkillRequest(
                raw_query=cleaned,
                intent=ConversationalIntent.COMPARE_INSTRUMENTS,
                market_category=resolved_list[0].asset_class,
                instruments=[r.symbol for r in resolved_list],
                timeframe=resolved_list[0].timeframe,
                resolved_requests=resolved_list,
            )
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.CLARIFICATION_NEEDED,
            needs_clarification=True,
            clarification_question="Please specify at least two clear instruments to compare.",
        )

    # 5. Market opportunity scan (e.g. "Find trading opportunities in forex")
    if any(w in low for w in ("opportunit", "scan", "setups in", "ideas in")):
        mkt = _detect_market_category(low)
        if mkt is not None:
            return ParsedSkillRequest(
                raw_query=cleaned,
                intent=ConversationalIntent.SCAN_MARKET,
                market_category=mkt,
            )
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.CLARIFICATION_NEEDED,
            needs_clarification=True,
            clarification_question=(
                "Which market or instruments would you like to scan for opportunities "
                "(crypto, forex, stocks, indices, or commodities)?"
            ),
        )

    if re.search(
        r"\b(?:forex|fx|crypto|cryptocurrency|stock|equity|index|commodity)\s+market\b", low
    ):
        mkt = _detect_market_category(low)
        if mkt is not None:
            return ParsedSkillRequest(
                raw_query=cleaned,
                intent=ConversationalIntent.SCAN_MARKET,
                market_category=mkt,
            )

    # 6. Single-instrument analysis
    try:
        resolved = resolve_conversational_request(cleaned)
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.ANALYZE_INSTRUMENT,
            market_category=resolved.asset_class,
            instruments=[resolved.symbol],
            timeframe=resolved.timeframe,
            resolved_requests=[resolved],
        )
    except MarketDataError:
        return ParsedSkillRequest(
            raw_query=cleaned,
            intent=ConversationalIntent.CLARIFICATION_NEEDED,
            market_category=_detect_market_category(low),
            needs_clarification=True,
            clarification_question=(
                "Could not unambiguously identify the instrument. "
                "Please specify the exact ticker/pair (e.g. BTCUSDT, EUR/USD, AAPL, SPX, or gold)."
            ),
        )


def build_skill_analysis_response(
    *,
    decision: DecisionReport,
    signal: StructuredTradeSignal,
    data_freshness: str,
    data_timestamp: datetime | None = None,
) -> SkillAnalysisResponse:
    """Format DecisionReport + StructuredTradeSignal into the 11-section skill response."""
    ts = data_timestamp or signal.data_timestamp
    news_and_events = list(decision.news_context) + list(decision.economic_event_context)
    if not news_and_events:
        news_and_events = ["No fresh, asset-relevant news or calendar events available."]

    strat_rows = [
        {
            "strategy": ev.strategy.name,
            "eligible": ev.eligible,
            "fit_score": ev.fit_score,
            "failed_conditions": ev.failed_conditions,
        }
        for ev in decision.strategy_evaluations
    ]

    reasons = list(decision.no_trade_conditions) + list(decision.missing_information)
    if not reasons and decision.decision.value != "NO_TRADE":
        reasons = [f"Qualified via {decision.preferred_strategy}."]

    return SkillAnalysisResponse(
        market_and_instrument={
            "symbol": signal.asset,
            "market": signal.market_type.value,
            "timeframe": signal.timeframe.value,
            "provider": signal.exchange_or_provider,
        },
        data_timestamp_and_freshness={
            "timestamp_utc": ts.astimezone(UTC).isoformat(),
            "freshness": data_freshness,
        },
        market_condition=decision.market_regime.value,
        relevant_technical_evidence=list(signal.supporting_technical_evidence),
        news_and_event_context=news_and_events,
        strategy_evaluations=strat_rows,
        signal=signal.direction.value,
        entry_and_invalidation={
            "entry_price": signal.entry_price,
            "invalidation_conditions": signal.invalidation_conditions,
        },
        stop_loss_and_targets={
            "stop_loss": signal.stop_loss,
            "take_profit_1": signal.take_profit_1,
            "take_profit_2": signal.take_profit_2,
            "take_profit_3": signal.take_profit_3,
            "risk_reward": signal.risk_reward,
        },
        position_sizing_and_risk={
            "position_size": signal.position_size,
            "size_unit": signal.size_unit,
            "risk_amount_usd": signal.risk_amount,
            "confidence_score": signal.confidence_assessment.score,
            "calibration_note": signal.confidence_assessment.calibration_note,
            "risk_warnings": signal.risk_warnings,
        },
        reasons_and_limitations=reasons,
    )


def validate_tool_symbol(symbol: str) -> str:
    """Validate and normalize an instrument symbol passed to a skill/MCP tool."""
    clean = symbol.strip().upper()
    if not clean or len(clean) > 32 or not re.match(r"^[A-Z0-9./^_-]+$", clean):
        raise TradeMindError(
            "Invalid instrument symbol.",
            context={"symbol": symbol},
        )
    return clean
