"""Optional FastMCP server exposing read-only TradeMind AI research tools."""

from __future__ import annotations

from typing import Any

from trademind.core.exceptions import ConfigurationError
from trademind.intelligence.integrations import IntegrationManager
from trademind.mcp.tools import TradeMindMCPTools


def create_mcp_server(tools: TradeMindMCPTools | None = None) -> Any:
    """Create a FastMCP server instance if the optional `mcp` package is installed."""
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ConfigurationError(
            "Optional 'mcp' package is not installed. Install with: pip install -e '.[mcp]'"
        ) from exc

    if tools is None:
        mgr = IntegrationManager()
        market = (
            mgr.build_market_data_adapter() if mgr.settings.market_data.provider != "none" else None
        )
        news = mgr.build_news_adapter() if mgr.settings.news.provider != "none" else None
        calendar = (
            mgr.build_calendar_adapter() if mgr.settings.calendar.provider != "none" else None
        )
        tools = TradeMindMCPTools(
            market_adapter=market, news_adapter=news, calendar_adapter=calendar
        )

    mcp = FastMCP("TradeMindAI")
    for fn in (
        tools.get_market_price,
        tools.get_historical_candles,
        tools.get_market_overview,
        tools.search_financial_news,
        tools.get_economic_calendar,
        tools.get_asset_information,
        tools.calculate_indicators,
        tools.analyze_market,
        tools.evaluate_strategies_and_signal,
        tools.get_paper_portfolio,
        tools.get_performance_summary,
    ):
        mcp.add_tool(fn)

    return mcp


if __name__ == "__main__":
    create_mcp_server().run()
