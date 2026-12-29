"""Streamlit interface of the agentic assistant.

    python ingest.py                 (once: document index)
    python db/create_database.py     (once: SQL database)
    streamlit run app.py
"""

import uuid

import streamlit as st
from langgraph.checkpoint.memory import InMemorySaver

from agentic.context import save_trace
from agentic.database import run_query
from agentic.graph import ALL_SOURCES, Assistant
from src.embedder import get_model
from src.vector_store import get_collection

ARCHITECTURES = {"single": "Single agent (3 tools)", "multi": "Multi-agent (orchestrator + specialists)"}
SOURCE_LABELS = {"documents": "📄 Documents", "sql": "🗄️ SQL database", "web": "🌐 Web"}
KIND_ICONS = {"document": "📄", "sql": "🗄️", "web": "🌐"}
EVENT_ICONS = {"guardrail": "🛡️", "llm": "🧠", "tool": "🔧", "reflection": "🔁", "wait": "⏳", "error": "⚠️"}
EXAMPLES = [
    "How long does the learning phase last?",
    "Which campaign had the best ROAS in November 2026?",
    "What is the latest version of the Meta Marketing API?",
    "Which Christmas Gifts ad set is stuck in the learning phase, and what does Meta recommend?",
    "Is our cost per click in November better than the current industry average?",
    "Audit my active campaigns: what should I fix first?",
    "How do I bake a chocolate cake?",
]

st.set_page_config(page_title="Meta Ads Copilot", page_icon="🧭", layout="centered")


def md(text: str) -> str:
    """Escape "$" so that Streamlit does not read prices as math formulas."""
    return text.replace("$", "\\$")


@st.cache_resource(show_spinner="Loading the document index and the database...")
def load_sources() -> tuple[int, int]:
    get_model()
    return get_collection().count(), run_query("SELECT COUNT(*) FROM daily_performance")[1][0][0]


@st.cache_resource
def shared_memory() -> InMemorySaver:
    return InMemorySaver()


@st.cache_resource(show_spinner=False)
def get_assistant(architecture: str, sources: tuple[str, ...], auditor: bool) -> Assistant:
    return Assistant(architecture, sources, auditor, memory=shared_memory())


def describe_event(event: dict) -> str:
    """One line of the trace, readable by a user."""
    text = f"{EVENT_ICONS.get(event['kind'], '•')} **{event['actor']}** · "
    if event["kind"] == "llm":
        calls = ", ".join(f"`{c['name']}`" for c in event["tool_calls"])
        tokens = event["input_tokens"] + event["output_tokens"]
        return text + (f"decides to call {calls}" if calls else "writes its text") + f" · {event['duration_s']} s · {tokens} tokens"
    if event["kind"] == "tool":
        return text + f"{'✅' if event['ok'] else '❌'} `{event['name']}` · {md(event['input'][:110])}"
    return text + f"{event['name']} · {md(str(event.get('output', ''))[:160])}"


def show_sources(sources: list[dict]) -> None:
    st.markdown("**Sources**")
    for s in sources:
        title = f"[{s['title']}]({s['url']})" if s["url"] else s["title"]
        detail = "" if s["kind"] == "sql" else f" · {s['detail']}" if s["detail"] else ""
        st.markdown(f"{KIND_ICONS[s['kind']]} [{s['id']}] {md(title)}{detail}")
        if s["kind"] == "sql":
            with st.expander(f"SQL query and result of [{s['id']}]"):
                st.code(s["detail"], language="sql", wrap_lines=True)
                st.code(s["text"], language=None)


def show_trace(result: dict) -> None:
    with st.expander(f"Full trace: {len(result['trace'])} actions", icon="🔍"):
        for event in result["trace"]:
            st.markdown(f"{event['step']}. {describe_event(event)}")
            body = "\n\n".join(str(event[k]) for k in ("input", "output") if event.get(k))
            if body:
                st.code(body, language=None, wrap_lines=True)


def show_result(result: dict, with_trace: bool) -> None:
    message = {"blocked": st.error, "error": st.error, "insufficient": st.warning, "out_of_scope": st.warning}.get(result["status"], st.markdown)
    message(md(result["answer"]))
    for warning in result["warnings"]:
        st.warning(md(warning), icon="🔎")
    if result["sources"]:
        show_sources(result["sources"])
    m = result["metrics"]
    st.caption(
        f"{ARCHITECTURES[result['architecture']]} · {result['model']} · {m['latency_s']} s"
        + (f" (+ {m['quota_wait_s']} s of API quota)" if m["quota_wait_s"] else "")
        + f" · {m['llm_calls']} LLM calls · {m['tool_calls']} tool calls · {m['input_tokens'] + m['output_tokens']:,} tokens"
    )
    if with_trace:
        show_trace(result)


if "turns" not in st.session_state:
    st.session_state.turns, st.session_state.thread_id = [], uuid.uuid4().hex

try:
    chunk_count, row_count = load_sources()
except RuntimeError as error:  # index or database not created yet
    st.error(str(error))
    st.stop()

with st.sidebar:
    st.header("Settings")
    architecture = st.radio("Architecture", list(ARCHITECTURES), format_func=ARCHITECTURES.get)
    selected = st.pills("Sources", ALL_SOURCES, default=ALL_SOURCES, format_func=SOURCE_LABELS.get, selection_mode="multi")
    auditor = st.toggle("Campaign auditor agent", value=True, disabled="sql" not in selected or "documents" not in selected,
                        help="Extra agent: complete health check of the active campaigns. Needs the documents and the SQL database.")
    with_trace = st.toggle("Show the full trace", help="Every decision, query, observation and check.")
    if st.button("New conversation", icon="🗑️", width="stretch"):
        st.session_state.turns, st.session_state.thread_id = [], uuid.uuid4().hex
    st.subheader("Try a question")
    for example in EXAMPLES:
        if st.button(example, width="stretch"):
            st.session_state.pending = example
    st.caption(f"{chunk_count} document chunks (Meta Help Center) · {row_count} days of campaign results (fictional store) · Web search")

st.title("🧭 Meta Ads Copilot")
st.caption("Agentic RAG: Meta's official documentation, the campaign database of a fictional store, and the Web. Not affiliated with Meta.")

for turn in st.session_state.turns:
    st.chat_message("user").markdown(md(turn["question"]))
    with st.chat_message("assistant"):
        show_result(turn["result"], with_trace)

question = st.chat_input("Ask about Meta ads, your campaign results or the market...") or st.session_state.pop("pending", None)
if question and not selected:
    st.warning("Select at least one source in the sidebar.")
elif question:
    st.chat_message("user").markdown(md(question))
    with st.chat_message("assistant"):
        sources = tuple(s for s in ALL_SOURCES if s in selected)
        assistant = get_assistant(architecture, sources, auditor and {"sql", "documents"} <= set(sources))
        with st.status("Working...", expanded=True) as status:
            for update in assistant.stream(question, st.session_state.thread_id):
                for event in update.get("events", []):
                    st.markdown(describe_event(event))
            result = update["result"]
            status.update(label=f"{result['metrics']['tool_calls']} tool calls, {result['metrics']['llm_calls']} LLM calls",
                          state="error" if result["status"] == "error" else "complete", expanded=False)
        show_result(result, with_trace)
    save_trace(question, result)
    st.session_state.turns.append({"question": question, "result": result})
