"""Command-line interface for TradeMind AI (doctor, paper, performance)."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.config import Settings, get_settings
from trademind.core.models import AssetClass, Timeframe
from trademind.execution.monitoring.runner import PaperTradingMonitorRunner
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.execution.tracking.analytics import PerformanceAnalyticsEngine
from trademind.execution.tracking.tracker import SignalTracker
from trademind.intelligence.calendar import (
    FinnhubCalendarAdapter,
    FMPCalendarAdapter,
    FREDAdapter,
    TradingEconomicsCalendarAdapter,
)
from trademind.intelligence.market_data import (
    PROVIDER_CAPABILITIES,
    AlphaVantageAdapter,
    BinanceAdapter,
    CoinGeckoAdapter,
    FinnhubAdapter,
    FMPAdapter,
)
from trademind.intelligence.news import (
    FinnhubNewsAdapter,
    FMPNewsAdapter,
    MarketNewsAPIAdapter,
    NewsAPIAdapter,
    OfficialRSSNewsAdapter,
)


class DoctorStatus(StrEnum):
    CONNECTED = "CONNECTED"
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    RATE_LIMITED = "RATE_LIMITED"
    UNAVAILABLE = "UNAVAILABLE"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    NOT_TESTED = "NOT_TESTED"


class ProviderDiagnostic(BaseModel):
    provider: str
    configured: bool
    status: DoctorStatus
    capabilities: list[str] = Field(default_factory=list)
    last_successful_request: datetime | None = None
    error_message: str | None = None


_DOCTOR_CAPABILITIES: dict[str, list[str]] = {
    "alphavantage": [
        c.value for c in PROVIDER_CAPABILITIES["alphavantage"].supported_asset_classes
    ],
    "finnhub_market": [c.value for c in PROVIDER_CAPABILITIES["finnhub"].supported_asset_classes],
    "fmp_market": [c.value for c in PROVIDER_CAPABILITIES["fmp"].supported_asset_classes],
    "finnhub_news": ["market_news", "company_news"],
    "newsapi": ["financial_news", "general_news"],
    "fmp_news": ["crypto_news", "forex_news"],
    "marketnewsapi": ["stock_news", "general_news"],
    "fred": ["us_macro_series"],
    "finnhub_calendar": ["economic_calendar"],
    "fmp_calendar": ["economic_calendar"],
    "tradingeconomics": ["economic_calendar"],
}


def _classify_error(exc: Exception) -> DoctorStatus:
    msg = str(exc).lower()
    if "401" in msg or "403" in msg or "invalid api key" in msg or "authentication" in msg:
        return DoctorStatus.AUTHENTICATION_FAILED
    if "429" in msg or "418" in msg or "rate" in msg:
        return DoctorStatus.RATE_LIMITED
    if "json" in msg or "unexpected" in msg or "invalid" in msg:
        return DoctorStatus.INVALID_RESPONSE
    return DoctorStatus.UNAVAILABLE


def run_doctor(
    settings: Settings | None = None, *, offline: bool = False
) -> list[ProviderDiagnostic]:
    """Check all providers without printing secrets; tests public/configured endpoints."""
    cfg = settings or get_settings()
    diagnostics: list[ProviderDiagnostic] = []

    # 1. Public providers (Binance, CoinGecko, Official RSS)
    public_checks: list[tuple[str, Any, list[str]]] = [
        (
            "binance",
            BinanceAdapter(),
            [c.value for c in PROVIDER_CAPABILITIES["binance"].supported_asset_classes],
        ),
        (
            "coingecko",
            CoinGeckoAdapter(),
            [c.value for c in PROVIDER_CAPABILITIES["coingecko"].supported_asset_classes],
        ),
    ]
    for name, adapter, caps in public_checks:
        if offline:
            diagnostics.append(
                ProviderDiagnostic(
                    provider=name,
                    configured=True,
                    status=DoctorStatus.NOT_TESTED,
                    capabilities=caps,
                    error_message="Offline mode requested.",
                )
            )
            adapter.close()
            continue
        health = adapter.health_check()
        adapter.close()
        if health.healthy:
            diagnostics.append(
                ProviderDiagnostic(
                    provider=name,
                    configured=True,
                    status=DoctorStatus.CONNECTED,
                    capabilities=caps,
                    last_successful_request=health.checked_at,
                )
            )
        else:
            diagnostics.append(
                ProviderDiagnostic(
                    provider=name,
                    configured=True,
                    status=_classify_error(RuntimeError(health.message)),
                    capabilities=caps,
                    error_message=health.message,
                )
            )

    # Official RSS check
    if offline:
        diagnostics.append(
            ProviderDiagnostic(
                provider="official_rss",
                configured=True,
                status=DoctorStatus.NOT_TESTED,
                capabilities=["central_bank_rss", "sec_rss"],
            )
        )
    else:
        rss = OfficialRSSNewsAdapter()
        try:
            items = rss.fetch_feed("fed_monetary", limit=1)
            diagnostics.append(
                ProviderDiagnostic(
                    provider="official_rss",
                    configured=True,
                    status=DoctorStatus.CONNECTED if items else DoctorStatus.INVALID_RESPONSE,
                    capabilities=["central_bank_rss", "sec_rss"],
                    last_successful_request=datetime.now(tz=UTC) if items else None,
                )
            )
        except Exception as exc:
            diagnostics.append(
                ProviderDiagnostic(
                    provider="official_rss",
                    configured=True,
                    status=_classify_error(exc),
                    capabilities=["central_bank_rss", "sec_rss"],
                    error_message=str(exc),
                )
            )
        finally:
            rss.close()

    # 2. Key-gated Market Data, News & Calendar providers
    md_key = cfg.market_data.api_key.get_secret_value().strip() if cfg.market_data.api_key else ""
    news_key = cfg.news.api_key.get_secret_value().strip() if cfg.news.api_key else ""
    cal_key = cfg.calendar.api_key.get_secret_value().strip() if cfg.calendar.api_key else ""

    key_checks: list[tuple[str, bool, str | None, Any]] = [
        (
            "alphavantage",
            cfg.market_data.provider == "alphavantage" and bool(md_key),
            md_key,
            lambda k: AlphaVantageAdapter(api_key=k).health_check(),
        ),
        (
            "finnhub_market",
            cfg.market_data.provider == "finnhub" and bool(md_key),
            md_key,
            lambda k: FinnhubAdapter(api_key=k).health_check(),
        ),
        (
            "fmp_market",
            cfg.market_data.provider == "fmp" and bool(md_key),
            md_key,
            lambda k: FMPAdapter(api_key=k).health_check(),
        ),
        (
            "finnhub_news",
            cfg.news.provider == "finnhub" and bool(news_key),
            news_key,
            lambda k: FinnhubNewsAdapter(api_key=k).fetch_market_news(limit=1),
        ),
        (
            "newsapi",
            cfg.news.provider == "newsapi" and bool(news_key),
            news_key,
            lambda k: NewsAPIAdapter(api_key=k).fetch_everything("market", limit=1),
        ),
        (
            "fmp_news",
            cfg.news.provider == "fmp" and bool(news_key),
            news_key,
            lambda k: FMPNewsAdapter(api_key=k).fetch_latest(limit=1),
        ),
        (
            "marketnewsapi",
            cfg.news.provider == "marketnewsapi" and bool(news_key),
            news_key,
            lambda k: MarketNewsAPIAdapter(api_key=k).fetch_ticker_or_general_news(limit=1),
        ),
        (
            "fred",
            cfg.calendar.provider == "fred" and bool(cal_key),
            cal_key,
            lambda k: FREDAdapter(api_key=k).fetch_series("FEDFUNDS", limit=1),
        ),
        (
            "finnhub_calendar",
            cfg.calendar.provider == "finnhub" and bool(cal_key),
            cal_key,
            lambda k: FinnhubCalendarAdapter(api_key=k).fetch_details(
                datetime.now(tz=UTC), datetime.now(tz=UTC)
            ),
        ),
        (
            "fmp_calendar",
            cfg.calendar.provider == "fmp" and bool(cal_key),
            cal_key,
            lambda k: FMPCalendarAdapter(api_key=k).fetch_details(
                datetime.now(tz=UTC), datetime.now(tz=UTC)
            ),
        ),
        (
            "tradingeconomics",
            cfg.calendar.provider == "tradingeconomics" and bool(cal_key),
            cal_key,
            lambda k: TradingEconomicsCalendarAdapter(api_key=k).fetch_details(
                datetime.now(tz=UTC), datetime.now(tz=UTC)
            ),
        ),
    ]

    for name, is_cfg, key_val, probe in key_checks:
        caps = _DOCTOR_CAPABILITIES.get(name, [])
        if not is_cfg or not key_val:
            diagnostics.append(
                ProviderDiagnostic(
                    provider=name,
                    configured=False,
                    status=DoctorStatus.NOT_CONFIGURED,
                    capabilities=caps,
                    error_message="Provider not selected or API key not set.",
                )
            )
            continue
        if offline:
            diagnostics.append(
                ProviderDiagnostic(
                    provider=name,
                    configured=True,
                    status=DoctorStatus.NOT_TESTED,
                    capabilities=caps,
                )
            )
            continue
        try:
            res = probe(key_val)
            if hasattr(res, "healthy") and not res.healthy:
                diagnostics.append(
                    ProviderDiagnostic(
                        provider=name,
                        configured=True,
                        status=_classify_error(RuntimeError(res.message)),
                        capabilities=caps,
                        error_message=res.message,
                    )
                )
            else:
                diagnostics.append(
                    ProviderDiagnostic(
                        provider=name,
                        configured=True,
                        status=DoctorStatus.CONNECTED,
                        capabilities=caps,
                        last_successful_request=datetime.now(tz=UTC),
                    )
                )
        except Exception as exc:
            diagnostics.append(
                ProviderDiagnostic(
                    provider=name,
                    configured=True,
                    status=_classify_error(exc),
                    capabilities=caps,
                    error_message=str(exc),
                )
            )

    return diagnostics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="trademind", description="TradeMind AI CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    doc_p = sub.add_parser("doctor", help="Verify configured market/news/calendar providers")
    doc_p.add_argument("--offline", action="store_true", help="Skip live HTTP probes")

    paper_p = sub.add_parser("paper", help="Run paper-trading monitor cycle(s)")
    paper_p.add_argument("--symbol", default="BTCUSDT")
    paper_p.add_argument("--market", default="crypto", choices=[m.value for m in AssetClass])
    paper_p.add_argument("--timeframe", default="1h", choices=[t.value for t in Timeframe])
    paper_p.add_argument("--cycles", type=int, default=1)
    paper_p.add_argument("--execute", action="store_true", help="Enable simulated paper orders")

    perf_p = sub.add_parser("performance", help="Inspect persisted paper-trading performance")
    perf_p.add_argument("--state-dir", default="data")

    news_p = sub.add_parser("news", help="Fetch and normalize official RSS/Atom financial news")
    news_p.add_argument("--feed", default="fed_monetary", help="Official feed key or URL")
    news_p.add_argument("--limit", type=int, default=5)
    news_p.add_argument("--symbol", default=None, help="Optional target symbol for relevance")

    ms_p = sub.add_parser("monitor-start", help="Run foreground monitoring scheduler")
    ms_p.add_argument("--symbol", default="BTCUSDT")
    ms_p.add_argument("--market", default="crypto", choices=[m.value for m in AssetClass])
    ms_p.add_argument("--timeframe", default="1h", choices=[t.value for t in Timeframe])
    ms_p.add_argument("--interval", type=int, default=60, help="Polling interval in seconds")
    ms_p.add_argument("--max-cycles", type=int, default=1, help="Stop after N cycles (0=forever)")
    ms_p.add_argument("--execute", action="store_true", help="Enable simulated paper orders")
    ms_p.add_argument("--state-dir", default="data")

    mstop_p = sub.add_parser("monitor-stop", help="Signal running scheduler to stop gracefully")
    mstop_p.add_argument("--state-dir", default="data")

    mstat_p = sub.add_parser("monitor-status", help="Inspect persisted scheduler & provider health")
    mstat_p.add_argument("--state-dir", default="data")

    rep_p = sub.add_parser("report", help="Inspect or export latest operational report")
    rep_p.add_argument("--state-dir", default="data")
    rep_p.add_argument("--out", default=None, help="Optional file path to export JSON report")

    args = parser.parse_args(argv)
    settings = get_settings()

    if args.command == "doctor":
        results = run_doctor(settings, offline=args.offline)
        print(json.dumps([r.model_dump(mode="json") for r in results], indent=2))
        if not args.offline and any(
            r.configured
            and r.status
            in (
                DoctorStatus.AUTHENTICATION_FAILED,
                DoctorStatus.RATE_LIMITED,
                DoctorStatus.UNAVAILABLE,
                DoctorStatus.INVALID_RESPONSE,
            )
            for r in results
        ):
            return 1
        return 0

    if args.command == "paper":
        if args.execute:
            settings = settings.model_copy(
                update={
                    "monitoring": settings.monitoring.model_copy(
                        update={"paper_execution_enabled": True}
                    )
                }
            )
        adapter = BinanceAdapter()
        try:
            runner = PaperTradingMonitorRunner(market_adapter=adapter, settings=settings)
            summaries = runner.run_loop(
                [(args.symbol, AssetClass(args.market), Timeframe(args.timeframe))],
                max_cycles=args.cycles,
            )
            print(json.dumps([s.model_dump(mode="json") for s in summaries], indent=2))
        finally:
            adapter.close()
        return 0

    if args.command == "performance":
        state_dir = Path(args.state_dir)
        paper_path = state_dir / "paper_state.json"
        tracker_path = state_dir / "signal_tracker.json"
        paper = (
            PaperTradingEngine.load_state(paper_path)
            if paper_path.is_file()
            else PaperTradingEngine()
        )
        tracker = SignalTracker.load(tracker_path) if tracker_path.is_file() else SignalTracker()
        p_rep = paper.portfolio_report()
        perf = PerformanceAnalyticsEngine().analyze_paper_performance(
            signals=tracker.list_records(),
            paper_trades=p_rep.trade_history,
            order_history=p_rep.order_history,
            initial_balance=p_rep.initial_balance,
            max_drawdown_pct=p_rep.max_drawdown_pct,
        )
        print(perf.model_dump_json(indent=2))
        return 0

    if args.command == "news":
        from trademind.intelligence.news import NewsProcessor, OfficialRSSNewsAdapter

        rss = OfficialRSSNewsAdapter()
        try:
            raw_articles = rss.fetch_feed(args.feed, limit=args.limit)
        finally:
            rss.close()
        processed = NewsProcessor().process(raw_articles, target_symbol=args.symbol)
        print(json.dumps([item.model_dump(mode="json") for item in processed], indent=2))
        return 0

    if args.command == "monitor-start":
        from trademind.execution.monitoring.scheduler import MonitoringScheduler, WatchlistItem

        mon_update: dict[str, object] = {"state_dir": args.state_dir}
        if args.execute:
            mon_update["paper_execution_enabled"] = True
        settings = settings.model_copy(
            update={"monitoring": settings.monitoring.model_copy(update=mon_update)}
        )
        adapter = BinanceAdapter()
        try:
            sched = MonitoringScheduler(market_adapter=adapter, settings=settings)
            wl = [
                WatchlistItem(
                    symbol=args.symbol,
                    asset_class=AssetClass(args.market),
                    timeframes=[Timeframe(args.timeframe)],
                    provider="binance",
                    analysis_interval_seconds=args.interval,
                )
            ]
            max_c = None if args.max_cycles == 0 else args.max_cycles
            reports = sched.run_forever(wl, interval_seconds=args.interval, max_cycles=max_c)
            print(json.dumps([r.model_dump(mode="json") for r in reports], indent=2))
        finally:
            adapter.close()
        return 0

    if args.command == "monitor-stop":
        from trademind.execution.monitoring.scheduler import MonitoringScheduler

        st = MonitoringScheduler.request_stop(args.state_dir)
        print(st.model_dump_json(indent=2))
        return 0

    if args.command == "monitor-status":
        from trademind.execution.monitoring.scheduler import (
            MonitoringScheduler,
            ProviderHealthTracker,
        )

        st = MonitoringScheduler.load_status(args.state_dir)
        health = ProviderHealthTracker(Path(args.state_dir) / "provider_health.json")
        print(
            json.dumps(
                {
                    "scheduler": st.model_dump(mode="json"),
                    "providers": [p.model_dump(mode="json") for p in health.list_states()],
                },
                indent=2,
            )
        )
        return 0

    if args.command == "report":
        report_path = Path(args.state_dir) / "operational_report.json"
        if not report_path.is_file():
            print(json.dumps({"error": "No operational_report.json found."}, indent=2))
            return 1
        content = report_path.read_text(encoding="utf-8")
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(content, encoding="utf-8")
        print(content)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
