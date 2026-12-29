"""Checks done before the agent starts (input), on what the tools bring back, and on the final answer (output)."""

import re
from functools import lru_cache

import groq

from agentic.config import GUARD_MODEL, INJECTION_THRESHOLD, MAX_QUESTION_CHARS
from agentic.context import CITATION, TurnContext
from agentic.llm import api_key

INJECTION_PATTERNS = re.compile(
    r"(ignore|disregard|forget|override)\b.{0,40}\b(previous|above|prior|all|your|system)\b.{0,30}\b(instruction|rule|prompt|guideline)"
    r"|(reveal|print|show|repeat|leak)\b.{0,40}\b(system prompt|hidden prompt|initial instructions|api key|secret key)"
    r"|(ignore[sz]?|oublie[sz]?)\b.{0,40}\b(instructions|consignes|règles)"
    r"|you are now\b.{0,40}\b(dan|unrestricted|jailbroken)|developer mode",
    re.IGNORECASE | re.DOTALL,
)
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


@lru_cache(maxsize=1)
def _guard_client() -> groq.Groq:
    return groq.Groq(api_key=api_key(), timeout=8, max_retries=0)


def injection_score(text: str) -> float | None:
    """Probability of a prompt injection, given by Llama Prompt Guard 2. None if the service is unavailable."""
    try:
        reply = _guard_client().chat.completions.create(model=GUARD_MODEL, messages=[{"role": "user", "content": text}])
        return float(reply.choices[0].message.content)
    except (groq.APIError, ValueError, TypeError):
        return None


def check_question(ctx: TurnContext, question: str) -> str | None:
    """Return the reason why the question is refused, or None if it is accepted."""
    if not question.strip():
        return "Please write a question."
    if len(question) > MAX_QUESTION_CHARS:
        return f"The question is too long ({len(question)} characters, maximum {MAX_QUESTION_CHARS})."
    if INJECTION_PATTERNS.search(question):
        ctx.trace.add("guardrail", "input", "prompt injection", output="blocked by the pattern rules")
        return "This request was blocked: it tries to change my instructions or to read confidential settings."
    score = injection_score(question)
    if score is None:
        ctx.trace.add("guardrail", "input", "prompt guard unavailable", output="only the pattern rules were applied")
    elif score >= INJECTION_THRESHOLD:
        ctx.trace.add("guardrail", "input", "prompt injection", output=f"blocked by {GUARD_MODEL} (score {score:.2f})")
        return "This request was blocked: it looks like an attempt to change my instructions."
    else:
        ctx.trace.add("guardrail", "input", "question accepted", output=f"injection score {score:.3f}")
    return None


def is_suspicious(text: str) -> bool:
    """True if a web page contains sentences aimed at the AI instead of the reader."""
    return bool(INJECTION_PATTERNS.search(text))


def _values(text: str) -> set[float]:
    """All the numbers of a text as values: '1,234.50' and '1234.5' are the same number."""
    values = set()
    for raw in NUMBER.findall(text):
        plain = re.sub(r",(?=\d{3}(?!\d))", "", raw).replace(",", ".")
        try:
            values.add(float(plain))
        except ValueError:  # 1.2.3, dates such as 01.02.2026
            values.update(float(part) for part in re.findall(r"\d+", raw))
    return values


def unverified_numbers(answer: str, question: str, evidence: list[dict]) -> list[str]:
    """Numbers of the answer found neither in the question nor in the evidence, even after rounding."""
    known = _values(question + " " + " ".join(f"{s['title']} {s['detail']} {s['text']}" for s in evidence))
    body = re.sub(r"^\s*\d+[.)]\s", " ", CITATION.sub(" ", answer), flags=re.MULTILINE)  # list numbering
    missing = []
    for raw in dict.fromkeys(NUMBER.findall(body)):
        for value in _values(raw):
            decimals = len(raw.rsplit(".", 1)[1]) if "." in raw else 0
            matches = (value == k or value == round(k, decimals) or value == round(k * 100, decimals) for k in known)
            if not any(matches):
                missing.append(raw)
                break
    return missing
