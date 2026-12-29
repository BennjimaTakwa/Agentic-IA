"""The RAG of the previous project, run WITHOUT any change to its code, with its tokens and time measured."""

import time

import groq

from agentic.config import MAX_QUOTA_WAIT_S
from agentic.context import Trace
from agentic.llm import QuotaExceeded, retry_after
from src import generator

ORIGINAL_CLIENT = generator.get_client


class MeteredClient:
    """Stands in front of the Groq client used by src/generator.py and records every call."""

    def __init__(self, trace: Trace):
        self.trace = trace
        self.chat = self.completions = self  # so that client.chat.completions.create(...) arrives below

    def create(self, **request):
        client = ORIGINAL_CLIENT().with_options(max_retries=0)
        for _ in range(4):
            start = time.perf_counter()
            try:
                response = client.chat.completions.create(**request)
            except groq.RateLimitError as error:
                delay = retry_after(error)
                if delay > MAX_QUOTA_WAIT_S:
                    raise QuotaExceeded(f"The daily quota is used up (next call in {delay / 60:.0f} min).") from error
                self.trace.wait(delay + 0.5)
                continue
            self.trace.add("llm", "classic_rag", request["model"], input_tokens=response.usage.prompt_tokens,
                           output_tokens=response.usage.completion_tokens, duration_s=round(time.perf_counter() - start, 2))
            return response
        raise RuntimeError("The LLM did not answer after several attempts.")


def ask_classic(question: str, **_) -> dict:
    trace = Trace()
    generator.get_client = lambda: MeteredClient(trace)
    try:
        answer = generator.answer_question(question)
    finally:
        generator.get_client = ORIGINAL_CLIENT
    kept = [c for c in answer.retrieved if c.similarity >= generator.keep_relevant.__defaults__[0]]
    return {
        "status": "insufficient" if answer.text == generator.NOT_ENOUGH_INFO else "answered",
        "answer": answer.text,
        "sources": [{"id": str(n), "kind": "document", "title": c.article_title, "url": c.article_url, "text": c.text, "detail": ""} for n, c in answer.sources],
        "evidence": [{"id": str(i), "kind": "document", "title": c.article_title, "url": c.article_url, "text": c.text, "detail": ""} for i, c in enumerate(kept, 1)],
        "metrics": trace.metrics(),
        "trace": trace.events,
    }
