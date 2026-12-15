"""Optional FastMCP server exposing validated, read/paper-only TradeMind AI tools."""

from __future__ import annotations

import importlib
import sys
from typing import Any

from trademind.core.exceptions import ConfigurationError
from trademind.core.logging import get_logger
from trademind.intelligence.integrations import IntegrationManager
from trademind.mcp.interface import TradeMindToolInterface
from trademind.mcp.tools import TradeMindMCPTools

logger = get_logger("trademind.mcp.server")


def _build_default_interface(tools: TradeMindMCPTools | None = None) -> TradeMindToolInterface:
    if tools is not None:
        return TradeMindToolInterface(tools=tools)
    mgr = IntegrationManager()
    market = (
        mgr.build_market_data_adapter() if mgr.settings.market_data.provider != "none" else None
    )
    news = mgr.build_news_adapter() if mgr.settings.news.provider != "none" else None
    calendar = mgr.build_calendar_adapter() if mgr.settings.calendar.provider != "none" else None
    return TradeMindToolInterface(
        market_adapter=market,
        news_adapter=news,
        calendar_adapter=calendar,
    )


def _load_mcp_server_class() -> type[Any]:
    """Load MCPServer (mcp>=2) with fallback to FastMCP (mcp<2)."""
    if "mcp" in sys.modules and sys.modules["mcp"] is None:
        raise ConfigurationError(
            "Optional 'mcp' package is not installed. Install with: pip install -e '.[mcp]'"
        )
    for mod_name, cls_name in (
        ("mcp.server.mcpserver", "MCPServer"),
        ("mcp.server.fastmcp", "FastMCP"),
    ):
        if mod_name in sys.modules and sys.modules[mod_name] is None:
            continue
        try:
            mod = importlib.import_module(mod_name)
            cls = getattr(mod, cls_name, None)
            if isinstance(cls, type):
                return cls
        except ImportError:
            continue
    raise ConfigurationError(
        "Optional 'mcp' package is not installed. Install with: pip install -e '.[mcp]'"
    )


def create_mcp_server(
    tools: TradeMindMCPTools | None = None,
    interface: TradeMindToolInterface | None = None,
) -> Any:
    """Create an MCP server instance if the optional `mcp` package is installed."""
    server_cls = _load_mcp_server_class()
    iface = interface or _build_default_interface(tools=tools)
    mcp = server_cls("TradeMindAI")
    for tool_name in iface.EXPOSED_TOOLS:
        mcp.add_tool(getattr(iface, tool_name))
    return mcp


def run_mcp_server(
    tools: TradeMindMCPTools | None = None,
    interface: TradeMindToolInterface | None = None,
) -> None:
    """Run the FastMCP server with graceful startup and resource cleanup."""
    iface = interface or _build_default_interface(tools=tools)
    mcp = create_mcp_server(interface=iface)
    logger.info("Starting TradeMindAI MCP server with %d tools.", len(iface.EXPOSED_TOOLS))
    try:
        mcp.run()
    except KeyboardInterrupt:
        logger.info("TradeMindAI MCP server interrupted; shutting down.")
    finally:
        iface.close()
        logger.info("TradeMindAI MCP server shutdown complete.")


if __name__ == "__main__":
    run_mcp_server()
