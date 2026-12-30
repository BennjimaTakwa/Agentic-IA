"""One function for every LLM call: it measures tokens and time, and handles quotas and API errors."""

import os
import re
import time
from functools import lru_cache

import groq
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_groq import ChatGroq

from agentic.config import (
    FALLBACK_MODEL, LLM_TIMEOUT_S, MAX_OUTPUT_TOKENS, MAX_QUOTA_WAIT_S, REASONING_EFFORT, TEMPERATURE,
)
from agentic.context import TurnContext
from src.config import PROJECT_ROOT

MAX_ATTEMPTS = 4
# Added to the messages after an invalid reply: sending the same request again usually gives the same error
NO_TOOL_LEFT = "No tool can be called any more. Write your answer now, as plain text, with the results above. Say what is missing."
INVALID_CALL = ("Your last reply was not valid. The only tools are: {names}. Call one with its exact name and arguments, or write your "
                "answer as plain text. There is no tool to run code: do the calculations yourself.")
INVALID_JSON = "Your last reply was not valid. Reply with one valid JSON object and nothing else."


class QuotaExceeded(RuntimeError):
    """The daily quota of the model is used up."""


def api_key() -> str:
    load_dotenv(PROJECT_ROOT / ".env")
    key = os.getenv("GROQ_API_KEY", "")
    if not key.startswith("gsk_"):
        raise RuntimeError("No Groq API key found: copy .env.example to .env and put your key in it.")
    return key


@lru_cache(maxsize=8)
def get_chat_model(model: str) -> ChatGroq:
    return ChatGroq(
        model=model,
        api_key=api_key(),
        temperature=TEMPERATURE,
        max_tokens=MAX_OUTPUT_TOKENS,
        reasoning_effort=REASONING_EFFORT,
        timeout=LLM_TIMEOUT_S,
        max_retries=0,  # retries are done below, so that the waiting time is measured
    )


def retry_after(error: groq.APIStatusError) -> float:
    """Seconds to wait before the next call, as given by the API."""
    try:
        return float(error.response.headers.get("retry-after", 10))
    except ValueError:
        return 10.0


def clean_text(text: str) -> str:
    """gpt-oss sometimes writes citations as 【D1】, 【D1†source】, [ D1 ] or [D1, S2]: turn them into [D1] and [D1][S2]."""
    text = re.sub(r"【([^】†]+)[^】]*】", r"[\1]", text)
    return re.sub(
        r"\[\s*((?:[DSW]\d+)(?:\s*[,;]\s*[DSW]\d+)*)\s*\]",
        lambda match: "".join(f"[{i}]" for i in re.findall(r"[DSW]\d+", match.group(1))),
        text,
    ).strip()


def tool_names(tools: list[dict]) -> str:
    return ", ".join(tool["function"]["name"] for tool in tools)


def call_llm(
    ctx: TurnContext, actor: str, messages: list[BaseMessage], tools: list | None = None, json_mode: bool = False,
    reasoning_effort: str = REASONING_EFFORT,
) -> AIMessage:
    """Call the LLM once and record the call in the trace. Waits and retries when the API asks for it."""
    model = ctx.model
    for attempt in range(1, MAX_ATTEMPTS + 1):
        runnable = get_chat_model(model)
        if tools:
            runnable = runnable.bind_tools(tools)
        if reasoning_effort != REASONING_EFFORT:
            runnable = runnable.bind(reasoning_effort=reasoning_effort)
        if json_mode:
            runnable = runnable.bind(response_format={"type": "json_object"})
        start = time.perf_counter()
        try:
            reply = runnable.invoke(messages)
        except groq.RateLimitError as error:
            delay = retry_after(error)
            if delay > MAX_QUOTA_WAIT_S:  # daily quota
                if ctx.allow_fallback and model != FALLBACK_MODEL:
                    ctx.trace.add("error", actor, "daily quota used up", output=f"{model} -> {FALLBACK_MODEL}")
                    model = ctx.model = FALLBACK_MODEL
                    continue
                raise QuotaExceeded(f"The daily quota of {model} is used up (next call in {delay / 60:.0f} min).") from error
            ctx.trace.add("wait", actor, "tokens per minute limit", output=f"waited {delay:.0f} s")
            ctx.trace.wait(delay + 0.5)
        except groq.BadRequestError as error:  # the model wrote an invalid tool call or invalid JSON
            ctx.trace.add("error", actor, "invalid LLM output, retried", output=str(error)[:300])
            if attempt >= 3:
                raise
            hint = INVALID_JSON if json_mode else INVALID_CALL.format(names=tool_names(tools)) if tools else NO_TOOL_LEFT
            messages = [*messages, HumanMessage(hint)]
        except (groq.APIConnectionError, groq.InternalServerError) as error:  # includes timeouts
            ctx.trace.add("error", actor, "API error, retried", output=str(error)[:300])
            if attempt >= 3:
                raise
            ctx.trace.wait(2 * attempt)
        else:
            usage = reply.usage_metadata or {}
            if reply.response_metadata.get("finish_reason") == "length":
                ctx.trace.add("error", actor, "reply cut", output=f"limit of {MAX_OUTPUT_TOKENS} output tokens reached")
            ctx.trace.add(
                "llm", actor, model,
                output=clean_text(str(reply.content))[:1500],
                tool_calls=[{"name": c["name"], "args": c["args"]} for c in reply.tool_calls],
                input_tokens=usage.get("input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
                duration_s=round(time.perf_counter() - start, 2),
            )
            return reply
    raise RuntimeError("The LLM did not answer after several attempts. Please try again in a minute.")
