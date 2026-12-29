"""MCP server (bonus): gives the sources of the project to any MCP client (Claude Desktop, IDE, another agent...).

    python mcp_server.py        (stdio transport: the client starts this command itself)

The tools are the same functions as in the agent, with the same protections (read-only SQL, web filtering).
"""

from typing import Callable

from mcp.server import MCPServer

from agentic.context import TurnContext
from agentic.database import describe_schema
from agentic.tools import query_database, search_documents, search_web

server = MCPServer("meta-ads-copilot", instructions="Sources about Meta ads: official documentation, campaign database of a fictional store, Web.")


def run(tool: Callable, argument: str) -> str:
    """Call a tool of the agent and add the list of its sources."""
    ctx = TurnContext()
    text, _ = tool(ctx, argument)
    links = [f"[{s['id']}] {s['title']} ({s['url']})" for s in ctx.evidence.all() if s["url"]]
    return text + ("\n\nSources:\n" + "\n".join(links) if links else "")


@server.tool()
def search_meta_documents(query: str) -> str:
    """Search the official Meta Help Center articles (auction, learning phase, bid strategies, budgets, scheduling...). English only."""
    return run(search_documents, query)


@server.tool()
def query_campaign_database(sql: str) -> str:
    """Run one read-only SQLite SELECT on the campaign database. Call get_database_schema first."""
    return run(query_database, sql)


@server.tool()
def get_database_schema() -> str:
    """Tables, columns, allowed values and period of the campaign database."""
    return describe_schema()


@server.tool()
def search_advertising_web(query: str) -> str:
    """Search the Web for recent information: news, versions, industry benchmarks."""
    return run(search_web, query)


if __name__ == "__main__":
    server.run()
