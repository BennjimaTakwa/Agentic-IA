"""The MCP server is started as a real process, and a real MCP client calls its tools."""

import asyncio
import sys

from mcp import Client, StdioServerParameters

from src.config import PROJECT_ROOT


def test_client_lists_and_calls_the_tools():
    async def session():
        server = StdioServerParameters(command=sys.executable, args=["mcp_server.py"], cwd=str(PROJECT_ROOT))
        async with Client(server) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            good = await client.call_tool("query_campaign_database", {"sql": "SELECT COUNT(*) AS n FROM campaigns"})
            bad = await client.call_tool("query_campaign_database", {"sql": "DROP TABLE campaigns"})
            return tools, good.content[0].text, bad.content[0].text

    tools, good, bad = asyncio.run(asyncio.wait_for(session(), 60))
    assert tools == {"search_meta_documents", "query_campaign_database", "get_database_schema", "search_advertising_web"}
    assert "8" in good
    assert "refused" in bad
