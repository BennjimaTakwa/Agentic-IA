"""Runs the tool calls decided by an LLM: in parallel, with a trace and without ever crashing the graph."""

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import groq
from langchain_core.messages import ToolMessage

from agentic.config import MAX_TOOL_CALLS_PER_STEP
from agentic.context import TurnContext
from agentic.llm import QuotaExceeded

# A tool or a specialist: receives the context and one text (query, SQL or task), returns (text, success)
Executor = Callable[[TurnContext, str], tuple[str, bool]]


def tool_spec(name: str, description: str, argument: str, argument_description: str) -> dict:
    """Describe a tool with one text argument, in the format expected by the LLM."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {argument: {"type": "string", "description": argument_description}},
                "required": [argument],
            },
        },
    }


SOURCE_TOOLS = {
    "documents": ("search_documents", tool_spec(
        "search_documents", "Search the official Meta Help Center articles.", "query", "Question or keywords, in English.")),
    "sql": ("query_database", tool_spec(
        "query_database", "Run one read-only SQL SELECT on the store's campaign database.", "sql", "SQLite SELECT query.")),
    "web": ("search_web", tool_spec(
        "search_web", "Search the Web for recent or external information.", "query", "Short keyword query.")),
}


def run_tool_calls(ctx: TurnContext, actor: str, tool_calls: list[dict], executors: dict[str, Executor]) -> list[ToolMessage]:
    """Execute the calls of one step and return one message per call, in the same order."""

    def run(call: dict) -> ToolMessage:
        name, argument = call["name"], next(iter(call["args"].values()), "")
        start = time.perf_counter()
        if name not in executors:
            content, ok = f"Unknown tool '{name}'. Available: {', '.join(executors)}.", False
        elif not isinstance(argument, str) or not argument.strip():
            content, ok = "The argument is missing.", False
        else:
            try:
                content, ok = executors[name](ctx, argument)
            except (QuotaExceeded, groq.APIError):  # the LLM itself is unavailable: stop and tell the user
                raise
            except Exception as error:  # a broken source must not stop the others
                content, ok = f"The tool failed: {type(error).__name__}: {str(error)[:200]}", False
        ctx.trace.add(
            "tool", actor, name, input=str(argument), output=content[:1500], ok=ok,
            duration_s=round(time.perf_counter() - start, 2),
        )
        return ToolMessage(content, tool_call_id=call["id"], name=name)

    accepted, refused = tool_calls[:MAX_TOOL_CALLS_PER_STEP], tool_calls[MAX_TOOL_CALLS_PER_STEP:]
    with ThreadPoolExecutor(max_workers=MAX_TOOL_CALLS_PER_STEP) as pool:
        messages = list(pool.map(run, accepted))
    return messages + [
        ToolMessage("Not executed: too many calls in one step.", tool_call_id=c["id"], name=c["name"]) for c in refused
    ]
