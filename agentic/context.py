"""What is shared by all the agents during ONE question: the evidence found and the trace of the actions.

The conversation itself (memory, counters, draft) lives in the LangGraph state, see graph.py.
"""

import json
import re
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime

from agentic.config import LOG_DIR, MAIN_MODEL

PREFIXES = {"document": "D", "sql": "S", "web": "W"}
CITATION = re.compile(r"\[([DSW]\d+)\]")


class EvidenceBook:
    """Numbers every source found: [D1] documents, [S1] SQL results, [W1] web pages."""

    def __init__(self) -> None:
        self._sources: dict[str, dict] = {}
        self._ids_by_key: dict[str, str] = {}
        self._lock = threading.Lock()  # tools can run in parallel
        self._shown: set[str] = set()  # sources that the current agent has already read in full

    def for_new_reader(self) -> "EvidenceBook":
        """Same sources and same numbering, for an agent that has read nothing yet."""
        book = EvidenceBook()
        book._sources, book._ids_by_key, book._lock = self._sources, self._ids_by_key, self._lock
        return book

    def add(self, kind: str, key: str, title: str, text: str, url: str = "", detail: str = "") -> tuple[str, bool]:
        """Store a source. Returns its id and whether it is new for this agent (the same chunk can be found twice)."""
        with self._lock:
            if key in self._ids_by_key:
                source_id = self._ids_by_key[key]
                is_new = source_id not in self._shown
                self._shown.add(source_id)
                return source_id, is_new
            prefix = PREFIXES[kind]
            source_id = f"{prefix}{sum(i.startswith(prefix) for i in self._sources) + 1}"
            self._sources[source_id] = {
                "id": source_id, "kind": kind, "title": title, "text": text, "url": url, "detail": detail,
            }
            self._ids_by_key[key] = source_id
            self._shown.add(source_id)
            return source_id, True

    def all(self) -> list[dict]:
        return list(self._sources.values())

    def cited_in(self, text: str) -> list[dict]:
        cited = list(dict.fromkeys(CITATION.findall(text)))
        return [self._sources[i] for i in cited if i in self._sources]

    def unknown_citations(self, text: str) -> list[str]:
        return [i for i in dict.fromkeys(CITATION.findall(text)) if i not in self._sources]


class Trace:
    """Ordered list of everything that happened: guardrails, LLM calls, tool calls, reflections, errors."""

    def __init__(self) -> None:
        self.events: list[dict] = []
        self._started = time.perf_counter()
        self._waits: list[tuple[float, float]] = []
        self._lock = threading.Lock()

    def add(self, kind: str, actor: str, name: str, **data) -> None:
        with self._lock:
            at = round(time.perf_counter() - self._started, 2)
            self.events.append({"step": len(self.events) + 1, "at_s": at, "kind": kind, "actor": actor, "name": name, **data})

    def wait(self, seconds: float) -> None:
        """Sleep because of the API quota, and remember it: it is not counted as execution time."""
        start = time.perf_counter()
        time.sleep(seconds)
        with self._lock:
            self._waits.append((start, time.perf_counter()))

    def quota_wait_s(self) -> float:
        """Total waiting time; waits that overlap (parallel agents) are counted once."""
        total, last_end = 0.0, 0.0
        for start, end in sorted(self._waits):
            total += max(0.0, end - max(start, last_end))
            last_end = max(last_end, end)
        return total

    def metrics(self) -> dict:
        llm = [e for e in self.events if e["kind"] == "llm"]
        wait = self.quota_wait_s()
        return {
            "latency_s": round(time.perf_counter() - self._started - wait, 2),
            "quota_wait_s": round(wait, 2),
            "llm_calls": len(llm),
            "tool_calls": sum(e["kind"] == "tool" for e in self.events),
            "input_tokens": sum(e["input_tokens"] for e in llm),
            "output_tokens": sum(e["output_tokens"] for e in llm),
        }


@dataclass
class TurnContext:
    """Created for each question and passed to every node of the graph (LangGraph runtime context)."""

    model: str = MAIN_MODEL
    allow_fallback: bool = True  # False in the benchmark: every answer must come from the same model
    user_messages: list[str] = field(default_factory=list)  # last questions of the user, to check the delegated tasks
    evidence: EvidenceBook = field(default_factory=EvidenceBook)
    trace: Trace = field(default_factory=Trace)

    def for_sub_agent(self) -> "TurnContext":
        """The context of a specialist: it shares everything, but it has not read the sources found by the others."""
        return replace(self, evidence=self.evidence.for_new_reader())


def save_trace(question: str, result: dict) -> None:
    """Append the full trace of a question to logs/traces-<date>.jsonl."""
    LOG_DIR.mkdir(exist_ok=True)
    now = datetime.now()
    record = {"time": now.isoformat(timespec="seconds"), "question": question, **result}
    with open(LOG_DIR / f"traces-{now:%Y-%m-%d}.jsonl", "a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
