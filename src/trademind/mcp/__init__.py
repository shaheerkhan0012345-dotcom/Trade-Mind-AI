"""Optional Model Context Protocol (MCP) read-only research server and tools."""

from trademind.mcp.interface import ToolResponse, TradeMindToolInterface
from trademind.mcp.server import create_mcp_server, run_mcp_server
from trademind.mcp.tools import TradeMindMCPTools

__all__ = [
    "ToolResponse",
    "TradeMindMCPTools",
    "TradeMindToolInterface",
    "create_mcp_server",
    "run_mcp_server",
]
