"""Streamlit interface of the agentic assistant.

    python ingest.py                 (once: document index)
    python db/create_database.py     (once: SQL database)
    streamlit run app.py

The colours and the font are in .streamlit/config.toml, the remaining details in assets/style.css.
"""

import re
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import streamlit as st
from langgraph.checkpoint.memory import InMemorySaver

from agentic.context import CITATION, save_trace
from agentic.database import data_period
from agentic.graph import ALL_SOURCES, Assistant
from src.embedder import get_model
from src.vector_store import get_collection

ROOT = Path(__file__).parent
ARCHITECTURES = {"single": "Single agent", "multi": "Multi-agent"}
ARCHITECTURE_NOTES = ["One agent uses every source itself.", "An orchestrator delegates to one specialist per source."]
SOURCE_LABELS = {"documents": "Meta’s help articles", "sql": "Campaign results", "web": "The web"}
SOURCE_COLORS = {"D": "blue", "S": "green", "W": "orange"}  # first letter of the source ids
SPACED_CITATION = re.compile(r"[ \u00a0]*" + CITATION.pattern)
EXAMPLES = {
    "Your campaigns": [
        "Which campaign had the best ROAS in November 2026?",
        "Audit my active campaigns: what should I fix first?",
    ],
    "Meta’s rules and news": [
        "How long does the learning phase last?",
        "What is the latest version of the Meta Marketing API?",
    ],
    "Both together": [
        "Which Christmas Gifts ad set is stuck in the learning phase, and what does Meta recommend?",
        "Is our cost per click in November better than the current industry average?",
    ],
    "Off topic, to see it decline": ["How do I bake a chocolate cake?"],
}

# The trace in plain words: who did it, then what was done
ACTORS = {
    "agent": "Agent", "orchestrator": "Orchestrator", "reviewer": "Reviewer", "auditor_agent": "Auditor",
    "documents_agent": "Documents specialist", "sql_agent": "Database specialist", "web_agent": "Web specialist",
    "input": "Safety check", "output": "Final check", "web": "Safety check",
}
TOOL_STEPS = {  # tool: (what the agent decides to do, what was done)
    "search_documents": ("search Meta’s help articles", "searched Meta’s help articles"),
    "query_database": ("query the campaign database", "queried the campaign database"),
    "search_web": ("search the web", "searched the web"),
    "ask_documents_agent": ("ask the documents specialist", "got an answer from the documents specialist"),
    "ask_sql_agent": ("ask the database specialist", "got an answer from the database specialist"),
    "ask_web_agent": ("ask the web specialist", "got an answer from the web specialist"),
    "audit_campaigns": ("audit the active campaigns", "audited the active campaigns"),
    "ask_auditor_agent": ("ask the auditor", "got the report of the auditor"),
    "measure": ("measure the last 7 days", "measured the last 7 days"),
    "detect": ("compare the results with Meta’s rules", "compared the results with Meta’s rules"),
    "advise": ("look up Meta’s recommendations", "looked up Meta’s recommendations"),
}
OTHER_STEPS = {
    "question accepted": "accepted the question",
    "prompt injection": "blocked the question",
    "prompt guard unavailable": "used the pattern rules only, the detection model is unavailable",
    "result removed": "removed a web page that contains instructions for an AI",
    "missing alerts added": "added alerts that were missing from the report",
    "invented period removed": "removed a period that you did not ask for",
    "accept": "approved the draft",
    "revise": "asked for a correction",
    "search": "asked for more evidence",
}


def md(text: str) -> str:
    """Escape "$", which Streamlit reads as a math formula, and replace the special hyphens and spaces that LLMs write."""
    return text.replace("$", "\\$").replace("\u2011", "-").replace("\u202f", "\u00a0")


def mark(source_id: str) -> str:
    return f":{SOURCE_COLORS[source_id[0]]}-badge[{source_id}]"


def cite(text: str) -> str:
    """Replace [D1] by a small mark, in the colour of this kind of source."""
    return SPACED_CITATION.sub(lambda m: f"\u00a0{mark(m[1])}", md(text))


def count(number: int, noun: str) -> str:
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def long_date(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{day.day} {day:%B %Y}"


@st.cache_resource(show_spinner="Opening the help articles and the campaign results...")
def load_sources() -> tuple[str, str]:
    """Check that the document index and the database exist. Returns the period of the campaign results."""
    get_model()
    get_collection()
    return data_period()


@st.cache_resource
def shared_memory() -> InMemorySaver:
    return InMemorySaver()


@st.cache_resource(show_spinner=False)
def get_assistant(architecture: str, sources: tuple[str, ...], auditor: bool) -> Assistant:
    return Assistant(architecture, sources, auditor, memory=shared_memory())


def describe_event(event: dict) -> str:
    """One step of the trace as a sentence."""
    kind, name, output = event["kind"], event["name"], md(str(event.get("output", "")))
    if kind == "llm":
        calls = [TOOL_STEPS.get(c["name"], (f"use {c['name']}",))[0] for c in event["tool_calls"]]
        written = {"agent": "wrote an answer", "orchestrator": "wrote an answer", "reviewer": "compared the draft with its sources"}
        action = f"decided to {' and '.join(calls)}" if calls else written.get(event["actor"], "wrote a report")
    elif kind == "tool":
        action = TOOL_STEPS.get(name, ("", f"used {name}"))[1] + ("" if event["ok"] else ", without a usable result")
    elif kind == "wait":
        action = f"{output} because of the API limit"
    elif kind == "error":
        action = f"had a problem: {name} ({output[:160]})"
    elif name == "final checks":
        action = "found no problem" if output == "no problem found" else "found something to verify"
    else:
        action = OTHER_STEPS.get(name, name)
    return f"**{ACTORS.get(event['actor'], event['actor'])}** {action}"


def show_table(text: str) -> None:
    """Show an SQL result, stored as text ("a | b" lines), as a table."""
    header, *rows = [line.split(" | ") for line in text.split("\n")]
    if any(len(row) != len(header) for row in rows) or len(set(header)) != len(header):
        st.code(text, language=None)
        return

    def value(cell: str) -> str | float | None:
        try:
            return None if cell == "NULL" else float(cell) if "." in cell else int(cell)
        except ValueError:
            return cell

    st.dataframe([dict(zip(header, map(value, row))) for row in rows], hide_index=True)


def show_sources(sources: list[dict]) -> None:
    st.markdown("**Sources**")
    with st.container(gap="xsmall"):
        for s in sources:
            title = f"[{md(s['title'])}]({s['url']})" if s["url"] else md(s["title"])
            origin = {"web": urlparse(s["url"]).netloc.removeprefix("www."), "document": s["detail"].split(", similarity")[0], "sql": ""}[s["kind"]]
            st.markdown(f"{mark(s['id'])} {title}" + (f" :gray[{origin}]" if origin else ""))
            if s["kind"] == "sql":
                with st.expander("See the query and its result", type="compact"):
                    show_table(s["text"])
                    st.code(s["detail"], language="sql", wrap_lines=True)


def show_steps(result: dict, key: str) -> None:
    """The full trace: every decision, query, observation and check."""
    m = result["metrics"]
    with st.expander("How this answer was found", type="compact"), st.container(key=f"steps-{key}"):
        waited = f", plus {m['quota_wait_s']:.0f} s waiting for the API limit" if m["quota_wait_s"] else ""
        st.caption(f"{ARCHITECTURES[result['architecture']]} with {result['model']}: {count(m['llm_calls'], 'model call')}, "
                   f"{count(m['tool_calls'], 'tool call')} and {count(m['input_tokens'] + m['output_tokens'], 'token')} in {m['latency_s']:.1f} s{waited}.")
        for event in result["trace"]:
            tokens = f", {count(event['input_tokens'] + event['output_tokens'], 'token')}" if event["kind"] == "llm" else ""
            st.markdown(f"{event['step']}. {describe_event(event)} :gray[at {event['at_s']:.1f} s{tokens}]")
            body = "\n\n".join(str(event[k]) for k in ("input", "output") if event.get(k))
            if body:
                st.code(body, language=None, wrap_lines=True)


def show_result(result: dict, key: str) -> None:
    {"error": st.error, "blocked": st.warning}.get(result["status"], st.markdown)(cite(result["answer"]))
    if result["warnings"]:
        st.warning("**Please verify.** " + " ".join(md(w) for w in result["warnings"]))
    if result["sources"]:
        show_sources(result["sources"])
    show_steps(result, key)


def question_input() -> None:
    st.chat_input("Ask a question about your ads", key="typed", on_submit=lambda: ask(st.session_state.typed))


def show_welcome() -> None:
    st.markdown("Ask about your Facebook and Instagram ads. The answers come from Meta’s help articles, your campaign results "
                "and the web, and each fact shows its source.")
    question_input()  # inside a container, it stays under the text instead of the bottom of the page
    with st.container(key="examples"):
        for topic, questions in EXAMPLES.items():
            left, right = st.columns([1, 2.4])
            left.caption(topic)
            for example in questions:
                right.button(example, type="tertiary", key=f"example-{example}", on_click=ask, args=(example,), wrap=True)


def ask(question: str) -> None:
    st.session_state.pending = question


def new_conversation() -> None:
    st.session_state.turns, st.session_state.thread_id = [], uuid.uuid4().hex


st.set_page_config(page_title="Meta Ads Copilot", page_icon=str(ROOT / "static" / "icon.svg"), layout="centered")
st.html(ROOT / "assets" / "style.css")
if "turns" not in st.session_state:
    new_conversation()

try:
    first_day, last_day = load_sources()
except RuntimeError as error:  # index or database not created yet
    st.error(str(error))
    st.stop()

question = st.session_state.pop("pending", None)

with st.sidebar:
    st.header("Olive & Co", anchor=False)
    st.caption(f"Home decoration store, fictional. Results from {long_date(first_day)} to {long_date(last_day)}.")
    st.button("New conversation", on_click=new_conversation, width="stretch")
    st.subheader("Where to look", anchor=False)
    with st.container(gap="xsmall"):
        sources = tuple(s for s in ALL_SOURCES if st.checkbox(SOURCE_LABELS[s], value=True, key=f"source-{s}"))
    st.subheader("Who answers", anchor=False)
    architecture = st.radio("Who answers", list(ARCHITECTURES), format_func=ARCHITECTURES.get, captions=ARCHITECTURE_NOTES, label_visibility="collapsed")
    can_audit = {"sql", "documents"} <= set(sources)
    auditor = st.checkbox("Campaign auditor", value=True, disabled=not can_audit,
                          help="An extra agent that checks all the active campaigns. It needs Meta’s help articles and the campaign results.")
    if st.session_state.turns or question:
        with st.expander("Example questions", type="compact"):
            for example in sum(EXAMPLES.values(), []):
                st.button(example, type="tertiary", key=f"example-{example}", on_click=ask, args=(example,), wrap=True)
    st.caption("Not affiliated with Meta.")

st.title("Meta Ads Copilot", anchor=False)
welcome = st.empty()  # emptied as soon as a question is asked, without waiting for the answer
if not st.session_state.turns and not question:
    with welcome.container():
        show_welcome()
else:
    question_input()

for number, turn in enumerate(st.session_state.turns):
    with st.container(key=f"turn-{number}"):
        st.container(key=f"question-{number}").markdown(md(turn["question"]))
        show_result(turn["result"], str(number))

if question and not sources:
    st.warning("Choose at least one place to look, in the sidebar.")
elif question:
    number = len(st.session_state.turns)
    with st.container(key=f"turn-{number}"):
        st.container(key=f"question-{number}").markdown(md(question))
        with st.status("Looking into it", expanded=True, type="compact"):
            assistant = get_assistant(architecture, sources, auditor and can_audit)
            for update in assistant.stream(question, st.session_state.thread_id):
                for event in update.get("events", []):
                    st.markdown(describe_event(event))
            result = update["result"]
    save_trace(question, result)
    st.session_state.turns.append({"question": question, "result": result})
    st.rerun()  # shows the answer in the same way as the previous ones
