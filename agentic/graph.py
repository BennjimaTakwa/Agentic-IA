"""The main LangGraph graph, used by both architectures.

    guard_input -> agent <-> tools
                     |
                  reflect -> (agent if the answer must be corrected) -> finalize

- single: the agent calls the three sources itself (documents, SQL, Web).
- multi:  the agent is an orchestrator, and its "tools" are three specialised agents.
"""

import json
import operator
import uuid
from datetime import date
from typing import Annotated, Iterator, TypedDict

import groq
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from agentic import prompts
from agentic.auditor import audit_campaigns
from agentic.config import (
    MAIN_MODEL, MAX_AGENT_STEPS, MAX_REVISIONS, MEMORY_ANSWER_CHARS, MEMORY_TURNS, OUT_OF_SCOPE,
)
from agentic.context import CITATION, TurnContext
from agentic.database import data_period
from agentic.execution import SOURCE_TOOLS, run_tool_calls, tool_spec
from agentic.guardrails import check_question, unverified_numbers
from agentic.llm import QuotaExceeded, call_llm, clean_text
from agentic.specialists import specialist_executor
from agentic.tools import TOOLS
from src.prompt import NOT_ENOUGH_INFO

ALL_SOURCES = ("documents", "sql", "web")
AUDIT_TOOLS = ("audit_campaigns", "ask_auditor_agent")
LAST_STEP = "Step limit reached. Write the final answer now with the evidence found, without calling a tool, and say what is missing."


class AgentState(TypedDict, total=False):
    question: str
    history: Annotated[list[dict], operator.add]  # conversation memory: kept from one question to the next
    messages: list  # work of the current question: reset by guard_input
    steps: int
    revisions: int
    blocked: str | None
    verdict: str
    result: dict


def is_out_of_scope(text: str) -> bool:
    return text.strip('" ').startswith(OUT_OF_SCOPE[:40])


def is_refusal(text: str) -> bool:
    return is_out_of_scope(text) or text.replace("’", "'").strip('" ').startswith(NOT_ENOUGH_INFO[:40])


def toolbox(architecture: str, sources: tuple[str, ...], auditor: bool) -> tuple[str, list[dict], dict]:
    """The prompt, the tools shown to the LLM and the functions that run them."""
    if architecture == "single":
        prompt = prompts.single_agent_prompt(sources, auditor)
        specs = [SOURCE_TOOLS[s][1] for s in sources]
        executors = {SOURCE_TOOLS[s][0]: TOOLS[SOURCE_TOOLS[s][0]] for s in sources}
        audit_name = "audit_campaigns"
    elif architecture == "multi":
        prompt = prompts.orchestrator_prompt(sources, auditor)
        specs = [tool_spec(f"ask_{s}_agent", f"Delegate a task to the {s} specialist.", "task", "Self-contained task.") for s in sources]
        executors = {f"ask_{s}_agent": specialist_executor(s) for s in sources}
        audit_name = "ask_auditor_agent"
    else:
        raise ValueError(f"Unknown architecture: {architecture}")
    if auditor:
        specs.append(tool_spec(audit_name, "Complete health check of the active campaigns against Meta's rules.",
                               "focus", "Campaign or ad set names, or 'all active campaigns'."))
        executors[audit_name] = audit_campaigns
    return prompt, specs, executors


def build_graph(architecture: str = "single", sources: tuple[str, ...] = ALL_SOURCES, auditor: bool = True, memory=None):
    system_prompt, specs, executors = toolbox(architecture, sources, auditor)
    actor = "agent" if architecture == "single" else "orchestrator"

    def guard_input(state: AgentState, runtime: Runtime[TurnContext]) -> dict:
        blocked = check_question(runtime.context, state["question"])
        messages = [SystemMessage(system_prompt)]
        for turn in state.get("history", [])[-MEMORY_TURNS:]:
            # The ids of past sources mean nothing now: remove them so that they are not cited again
            answer = CITATION.sub("", turn["answer"])[:MEMORY_ANSWER_CHARS]
            messages += [HumanMessage(turn["question"]), AIMessage(answer)]
        messages.append(HumanMessage(state["question"]))
        runtime.context.user_messages = [m.content for m in messages if isinstance(m, HumanMessage)]
        return {"blocked": blocked, "messages": messages, "steps": 0, "revisions": 0, "verdict": "", "result": {}}

    def agent(state: AgentState, runtime: Runtime[TurnContext]) -> dict:
        last = state["steps"] + 1 >= MAX_AGENT_STEPS
        messages = state["messages"] + ([HumanMessage(LAST_STEP)] if last else [])
        reply = call_llm(runtime.context, actor, messages, tools=None if last else specs)
        return {"messages": state["messages"] + [reply], "steps": state["steps"] + 1}

    def tools(state: AgentState, runtime: Runtime[TurnContext]) -> dict:
        calls = state["messages"][-1].tool_calls
        results = run_tool_calls(runtime.context, actor, calls, executors)
        # An audit asked alone is already a complete, sourced report: it is the answer. Rewriting it adds a cost and errors.
        first_step = not any(isinstance(m, ToolMessage) for m in state["messages"])
        if first_step and len(calls) == 1 and calls[0]["name"] in AUDIT_TOOLS and runtime.context.evidence.cited_in(results[0].content):
            results.append(AIMessage(results[0].content))
        return {"messages": state["messages"] + results}

    def reflect(state: AgentState, runtime: Runtime[TurnContext]) -> dict:
        """Check the draft: first with exact rules, then with the LLM."""
        ctx = runtime.context
        draft = clean_text(str(state["messages"][-1].content))
        action, feedback = review(ctx, state, draft)
        ctx.trace.add("reflection", "reviewer", action, output=feedback)
        if action == "accept":
            return {"verdict": "accept"}
        note = HumanMessage(f"Reviewer feedback ({action}): {feedback}\nCorrect your answer. "
                            "Use a tool only if evidence is missing. Write only the final answer, without mentioning the review.")
        return {"verdict": action, "revisions": state["revisions"] + 1, "messages": state["messages"] + [note]}

    def finalize(state: AgentState, runtime: Runtime[TurnContext]) -> dict:
        """Output guardrail: only existing sources can be cited, and unverified figures are reported."""
        ctx = runtime.context
        if state["blocked"]:
            return {"result": {"status": "blocked", "answer": state["blocked"], "sources": [], "warnings": []}}
        answer, warnings = clean_text(str(state["messages"][-1].content)), []
        for source_id in ctx.evidence.unknown_citations(answer):
            answer = answer.replace(f"[{source_id}]", "")
            warnings.append(f"A citation to a source that does not exist was removed ({source_id}).")
        evidence = ctx.evidence.all()
        if numbers := unverified_numbers(answer, known_text(state), evidence):
            warnings.append(f"Figures computed by the model or not found in the sources: {', '.join(numbers)}.")
        sources = ctx.evidence.cited_in(answer)
        if evidence and not sources and not is_refusal(answer):
            warnings.append("The answer does not cite its sources.")
        if failed := sources_without_result(ctx.trace.events):
            warnings.append(f"No usable result from: {', '.join(failed)}. The answer may be incomplete.")
        if not answer:
            answer, status = "The model returned an empty answer. Please rephrase the question.", "error"
        else:
            status = "out_of_scope" if is_out_of_scope(answer) else "insufficient" if is_refusal(answer) else "answered"
        ctx.trace.add("guardrail", "output", "final checks", output="; ".join(warnings) or "no problem found")
        return {
            "history": [{"question": state["question"], "answer": answer}],
            "result": {"status": status, "answer": answer, "sources": sources, "warnings": warnings},
        }

    def after_agent(state: AgentState) -> str:
        reply = state["messages"][-1]
        if reply.tool_calls:
            return "tools"
        if state["revisions"] >= MAX_REVISIONS or state["steps"] >= MAX_AGENT_STEPS:
            return "finalize"
        # "Not enough information" is accepted only after a search: the agent cannot know it without looking
        searched = any(isinstance(m, ToolMessage) for m in state["messages"])
        if is_out_of_scope(str(reply.content)) or (searched and is_refusal(str(reply.content))):
            return "finalize"
        return "reflect"

    graph = StateGraph(AgentState, context_schema=TurnContext)
    for node in (guard_input, agent, tools, reflect, finalize):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "guard_input")
    graph.add_conditional_edges("guard_input", lambda s: "finalize" if s["blocked"] else "agent", ["agent", "finalize"])
    graph.add_conditional_edges("agent", after_agent, ["tools", "reflect", "finalize"])
    graph.add_conditional_edges("tools", lambda s: "finalize" if isinstance(s["messages"][-1], AIMessage) else "agent", ["agent", "finalize"])
    graph.add_conditional_edges("reflect", lambda s: "finalize" if s["verdict"] == "accept" else "agent", ["agent", "finalize"])
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=memory or InMemorySaver(), name=architecture)


def sources_without_result(events: list[dict]) -> list[str]:
    """Sources that were called and never answered, so that the user knows when a source is unavailable."""
    tool_events = [e for e in events if e["kind"] == "tool"]
    worked = {e["name"] for e in tool_events if e["ok"]}
    names = {"search_documents": "documents", "query_database": "SQL database", "search_web": "Web"}
    return [label for tool, label in names.items() if tool not in worked and any(e["name"] == tool for e in tool_events)]


def known_text(state: AgentState) -> str:
    """Figures given by the user, by a previous answer or by the instructions (dates) are not 'invented'."""
    turns = state.get("history", [])[-MEMORY_TURNS:]
    return " ".join([state["question"], date.today().isoformat(), *data_period()] + [f"{t['question']} {t['answer']}" for t in turns])


def review(ctx: TurnContext, state: AgentState, draft: str) -> tuple[str, str]:
    """Return (action, feedback) for a draft answer."""
    evidence = ctx.evidence.all()
    tools_used = [e for e in ctx.trace.events if e["kind"] == "tool"]
    numbers = unverified_numbers(draft, known_text(state), evidence)
    unknown = ctx.evidence.unknown_citations(draft)
    if not evidence:  # nothing to compare with: exact rules are enough, no LLM call
        if not tools_used and (is_refusal(draft) or not state.get("history")):
            return "search", "No source was consulted. Search with your tools before you answer or conclude that the information is missing."
        if numbers:
            return "revise", f"These figures have no source: {', '.join(numbers)}. Remove them."
        return "accept", "no evidence to check"
    cited = ctx.evidence.cited_in(draft)
    if not cited:
        return "revise", "The answer cites no source. Add the source id after each fact, for example [D1] or [S1]."
    if any(e["kind"] == "llm" and e["actor"] == "reviewer" for e in ctx.trace.events):
        return "accept", "already corrected after the review"

    evidence_text = "\n\n".join(f"[{s['id']}] {s['title']} {s['detail'] if s['kind'] == 'sql' else ''}\n{s['text'][:3000 if s['kind'] == 'sql' else 1200]}" for s in cited)
    actions = "\n".join(f"- {e['name']}({e['input'][:150]}) -> {'ok' if e['ok'] else 'nothing useful'}" for e in tools_used)
    request = (
        f"Question: {state['question']}\n\nActions already done:\n{actions}\n\nEvidence cited by the draft:\n{evidence_text[:9000]}\n\n"
        f"Automatic checks:\n- figures not found as such in the evidence (they may be correct calculations, verify them): {', '.join(numbers) or 'none'}\n"
        f"- citations that do not exist: {', '.join(unknown) or 'none'}\n\nDraft answer:\n{draft}"
    )
    reply = call_llm(ctx, "reviewer", [SystemMessage(prompts.REFLECTION_PROMPT), HumanMessage(request)], json_mode=True)
    try:
        verdict = json.loads(str(reply.content))
        action = verdict["action"] if verdict["action"] in ("accept", "revise", "search") else "accept"
        return action, str(verdict.get("feedback", ""))
    except (json.JSONDecodeError, KeyError, TypeError):
        return "accept", "the review could not be read"


class Assistant:
    """Entry point used by the app, the tests, the benchmark and the MCP server."""

    def __init__(self, architecture: str = "single", sources: tuple[str, ...] = ALL_SOURCES, auditor: bool = True, memory=None):
        """memory: a LangGraph checkpointer, shared by the app so that the conversation survives a change of settings."""
        self.architecture = architecture
        self.graph = build_graph(architecture, sources, auditor, memory)

    def stream(self, question: str, thread_id: str, model: str = MAIN_MODEL, allow_fallback: bool = True) -> Iterator[dict]:
        """Yield {"events": [...]} after each step, then {"result": {...}} at the end."""
        ctx = TurnContext(model=model, allow_fallback=allow_fallback)
        config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 40}
        sent, result = 0, {}
        try:
            for update in self.graph.stream({"question": question}, config, context=ctx, stream_mode="updates"):
                result = next(iter(update.values()), {}).get("result") or result
                yield {"events": ctx.trace.events[sent:]}
                sent = len(ctx.trace.events)
        except (QuotaExceeded, groq.APIError, RuntimeError) as error:
            ctx.trace.add("error", self.architecture, type(error).__name__, output=str(error)[:500])
            result = {"status": "error", "answer": f"The answer could not be generated: {error}", "sources": [], "warnings": []}
        yield {"result": {**result, "model": ctx.model, "architecture": self.architecture,
                          "metrics": ctx.trace.metrics(), "trace": ctx.trace.events, "evidence": ctx.evidence.all()}}

    def ask(self, question: str, thread_id: str | None = None, **options) -> dict:
        """Answer a question. Without thread_id, the question starts a new conversation."""
        for update in self.stream(question, thread_id or uuid.uuid4().hex, **options):
            result = update.get("result")
        return result
