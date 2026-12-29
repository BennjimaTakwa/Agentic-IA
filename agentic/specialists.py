"""Architecture 2: the specialised agents. Each one is a small LangGraph graph with a single tool."""

from functools import lru_cache
from typing import TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from agentic.config import MAX_SPECIALIST_STEPS
from agentic.context import TurnContext
from agentic.execution import SOURCE_TOOLS, Executor, run_tool_calls
from agentic.llm import call_llm, clean_text
from agentic.prompts import specialist_prompt
from agentic.tools import TOOLS

LAST_STEP = "Step limit reached. Write your report now with what you found, without calling a tool, and say what is missing."


class SpecialistState(TypedDict):
    messages: list
    steps: int


@lru_cache(maxsize=3)
def build_specialist(source: str):
    """think -> act -> think ... until the specialist writes its report."""
    tool_name, spec = SOURCE_TOOLS[source]
    actor = f"{source}_agent"

    def think(state: SpecialistState, runtime: Runtime[TurnContext]) -> dict:
        last = state["steps"] + 1 >= MAX_SPECIALIST_STEPS
        messages = state["messages"] + ([HumanMessage(LAST_STEP)] if last else [])
        reply = call_llm(runtime.context, actor, messages, tools=None if last else [spec])
        return {"messages": state["messages"] + [reply], "steps": state["steps"] + 1}

    def act(state: SpecialistState, runtime: Runtime[TurnContext]) -> dict:
        calls = state["messages"][-1].tool_calls
        return {"messages": state["messages"] + run_tool_calls(runtime.context, actor, calls, {tool_name: TOOLS[tool_name]})}

    graph = StateGraph(SpecialistState, context_schema=TurnContext)
    graph.add_node("think", think)
    graph.add_node("act", act)
    graph.add_edge(START, "think")
    graph.add_conditional_edges("think", lambda s: "act" if s["messages"][-1].tool_calls else END, ["act", END])
    graph.add_edge("act", "think")
    return graph.compile(name=actor, checkpointer=False)  # no memory: the task contains everything


def specialist_executor(source: str) -> Executor:
    """Lets the orchestrator call a specialist like a tool."""

    def delegate(ctx: TurnContext, task: str) -> tuple[str, bool]:
        start = {"messages": [SystemMessage(specialist_prompt(source)), HumanMessage(f"Task: {task}")], "steps": 0}
        report = clean_text(str(build_specialist(source).invoke(start, context=ctx)["messages"][-1].content))
        return report or "The specialist returned an empty report.", bool(report)

    return delegate
