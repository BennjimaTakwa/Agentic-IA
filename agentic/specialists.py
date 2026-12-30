"""Architecture 2: the specialised agents. Each one is a small LangGraph graph with a single tool."""

import re
from functools import lru_cache
from typing import TypedDict

import groq
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from agentic.config import MAX_SPECIALIST_STEPS
from agentic.context import TurnContext
from agentic.execution import SOURCE_TOOLS, Executor, run_tool_calls
from agentic.llm import call_llm, clean_text
from agentic.prompts import specialist_prompt
from agentic.tools import TOOLS

WHOLE_PERIOD_NOTE = "Note: the user gave no period, so these figures cover the whole period of the data, not the last days or months.\n\n"
LAST_STEP = "Step limit reached. Write your report now with what you found, without calling a tool, and say what is missing."


RELATIVE_PERIOD = re.compile(
    r",?\s+(?:(?:in|during|over|for|from|within)\s+)?(?:the\s+)?(?:last|past|previous|most recent)\s+(?:\w+\s+)?(?:days?|weeks?|months?|quarters?|years?)\b",
    re.IGNORECASE,
)
# Any mention of time by the user, in English or in French
TIME_WORDS = re.compile(
    r"\b(?:days?|weeks?|months?|quarters?|years?|today|yesterday|recent\w*|current\w*|latest|now|since|jours?|semaines?|mois|trimestres?|ann[ée]es?|"
    r"hier|aujourd|r[ée]cen\w*|actuel\w*|derni[eè]re?s?|depuis|20\d\d|january|february|march|april|may|june|july|august|september|october|november|"
    r"december|janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[uû]t|septembre|octobre|novembre|d[ée]cembre)",
    re.IGNORECASE,
)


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
        try:
            reply = call_llm(runtime.context, actor, messages, tools=None if last else [spec])
        except groq.BadRequestError:  # it keeps writing invalid tool calls: its results are still useful to the orchestrator
            found = [str(m.content) for m in state["messages"] if isinstance(m, ToolMessage)]
            if not found:
                raise
            runtime.context.trace.add("error", actor, "no report written, raw results sent", output=f"{len(found)} results")
            reply = AIMessage("The specialist could not write its report. Its raw results:\n\n" + "\n\n".join(found))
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


def remove_invented_period(task: str, user_messages: list[str]) -> str:
    """The orchestrator sometimes adds "in the last 30 days" to a question without any period, which changes the answer.

    Asking it not to do so was not enough, so an exact rule removes a relative period that the user never mentioned.
    """
    if TIME_WORDS.search(" ".join(user_messages)):
        return task
    return RELATIVE_PERIOD.sub(" over the whole period of the data", task)


def specialist_executor(source: str) -> Executor:
    """Lets the orchestrator call a specialist like a tool."""

    def delegate(ctx: TurnContext, task: str) -> tuple[str, bool]:
        checked = remove_invented_period(task, ctx.user_messages)
        if checked != task:
            ctx.trace.add("guardrail", "orchestrator", "invented period removed", output=f"{task} -> {checked}")
        start = {"messages": [SystemMessage(specialist_prompt(source)), HumanMessage(f"Task: {checked}")], "steps": 0}
        report = clean_text(str(build_specialist(source).invoke(start, context=ctx.for_sub_agent())["messages"][-1].content))
        if not report:
            return "The specialist returned an empty report.", False
        # Without this note, the orchestrator repeats its invented period next to a figure of the whole period
        return (WHOLE_PERIOD_NOTE + report if checked != task else report), True

    return delegate
