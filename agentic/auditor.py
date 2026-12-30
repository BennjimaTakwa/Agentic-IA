"""Bonus agent: the campaign auditor.

A generic agent must guess which checks to do and write several SQL queries, with a risk of error each time.
The auditor always does the same complete check: the metrics come from fixed SQL, the alerts from the
numeric rules published by Meta, and the LLM is used once, to write the report.

    measure (SQL) -> detect (rules) -> advise (documents) -> report (LLM)
"""

import re
from functools import lru_cache
from typing import TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from agentic.config import AUDIT_REASONING_EFFORT
from agentic.context import TurnContext
from agentic.database import format_rows, run_query
from agentic.llm import call_llm, clean_text
from agentic.prompts import AUDIT_PROMPT
from src.retriever import retrieve

METRICS_SQL = """
WITH last_day AS (SELECT MAX(date) AS d FROM daily_performance)
SELECT c.name AS campaign, a.name AS ad_set, c.objective, c.bid_strategy, c.control_value, a.daily_budget_usd,
       a.last_significant_edit,
       (SELECT SUM(e.conversions) FROM daily_performance e WHERE e.ad_set_id = a.ad_set_id
          AND e.date >= a.last_significant_edit AND e.date < DATE(a.last_significant_edit, '+7 day')) AS conversions_week_after_edit,
       SUM(p.spend_usd) AS spend_7d, SUM(p.conversions) AS conversions_7d,
       SUM(p.spend_usd) / NULLIF(SUM(p.conversions), 0) AS cost_per_conversion_7d,
       SUM(p.revenue_usd) / NULLIF(SUM(p.spend_usd), 0) AS roas_7d
FROM campaigns c JOIN ad_sets a ON a.campaign_id = c.campaign_id
     JOIN daily_performance p ON p.ad_set_id = a.ad_set_id, last_day
WHERE c.status = 'Active' AND p.date > DATE(last_day.d, '-7 day')
GROUP BY a.ad_set_id ORDER BY spend_7d DESC
"""

LEARNING_EVENTS = 50  # "about 50 optimization events in the week after your last significant edit"
BUDGET_TO_GOAL = 5  # "your daily budget should be at least 5 times the amount of your cost per result goal"

# For each kind of alert, the search that finds Meta's recommendation
GUIDANCE_QUERIES = {
    "learning": "How to fix learning limited ad sets",
    "budget": "Minimum daily budget with a cost per result goal",
    "cost": "Costs above the cost per result goal, when to adjust it",
    "roas": "ROAS below the ROAS goal, how to adjust",
}


class AuditState(TypedDict, total=False):
    focus: str
    rows: list[dict]
    metrics_text: str
    alerts: list[tuple[str, str]]
    strengths: list[str]
    guidance: str
    report: str


def detect_alerts(rows: list[dict]) -> list[tuple[str, str]]:
    """Apply Meta's numeric rules to the metrics. Pure Python: same data, same alerts."""
    alerts = []
    for r in rows:
        goal = r["control_value"]
        spend = f"7-day spend ${r['spend_7d']:.0f}"
        if r["objective"] in ("Sales", "Leads") and r["conversions_week_after_edit"] < LEARNING_EVENTS:
            alerts.append(("learning", f"{r['ad_set']}: {r['conversions_week_after_edit']} conversions in the week after its last "
                           f"significant edit ({r['last_significant_edit']}), under about {LEARNING_EVENTS}: risk of Learning limited; {spend}"))
        if r["bid_strategy"] == "Cost per result goal":
            if r["daily_budget_usd"] < BUDGET_TO_GOAL * goal:
                alerts.append(("budget", f"{r['ad_set']}: daily budget ${r['daily_budget_usd']:.0f} is under {BUDGET_TO_GOAL} x "
                               f"the ${goal:.0f} goal (${BUDGET_TO_GOAL * goal:.0f})"))
            if r["cost_per_conversion_7d"] and r["cost_per_conversion_7d"] > goal:
                alerts.append(("cost", f"{r['ad_set']}: 7-day cost per conversion ${r['cost_per_conversion_7d']:.2f} "
                               f"for a goal of ${goal:.0f}; {spend}"))
        if r["bid_strategy"] == "ROAS goal" and r["roas_7d"] < goal:
            alerts.append(("roas", f"{r['ad_set']}: 7-day ROAS {r['roas_7d']:.2f} for a goal of {goal:.1f}; {spend}"))
    return alerts


def detect_strengths(rows: list[dict]) -> list[str]:
    """Sales and leads ad sets without any alert. Also computed: the LLM once praised campaigns that were under their goal."""
    healthy = [r for r in rows if r["objective"] in ("Sales", "Leads") and not detect_alerts([r]) and r["conversions_7d"]]
    return [f"{r['ad_set']}: no alert, 7-day cost per conversion ${r['cost_per_conversion_7d']:.2f}"
            + (f", 7-day ROAS {r['roas_7d']:.2f}" if r["objective"] == "Sales" else "") for r in healthy]


def measure(state: AuditState, runtime: Runtime[TurnContext]) -> dict:
    columns, rows, _ = run_query(METRICS_SQL)
    focus = state["focus"].lower()
    selected = [r for r in rows if r[0].lower() in focus or r[1].lower() in focus] or rows  # no name given: all
    text = format_rows(columns, selected)
    source_id, _ = runtime.context.evidence.add(
        "sql", "audit:" + text, "Audit of the active campaigns (fixed SQL query)", text, detail=" ".join(METRICS_SQL.split()))
    runtime.context.trace.add("tool", "auditor_agent", "measure", input="fixed SQL query", output=text[:1500], ok=True)
    return {"rows": [dict(zip(columns, r)) for r in selected], "metrics_text": f"[{source_id}]\n{text}"}


def detect(state: AuditState, runtime: Runtime[TurnContext]) -> dict:
    alerts, strengths = detect_alerts(state["rows"]), detect_strengths(state["rows"])
    runtime.context.trace.add("tool", "auditor_agent", "detect", input="Meta's numeric rules",
                              output="\n".join([text for _, text in alerts] + strengths) or "no alert", ok=True)
    return {"alerts": alerts, "strengths": strengths}


def advise(state: AuditState, runtime: Runtime[TurnContext]) -> dict:
    passages = {}
    for kind in dict.fromkeys(kind for kind, _ in state["alerts"]):
        for chunk in retrieve(GUIDANCE_QUERIES[kind], top_k=2):
            source_id, _ = runtime.context.evidence.add(
                "document", chunk.id, chunk.article_title, chunk.text, chunk.article_url, f"{chunk.source}, page {chunk.page}")
            passages[source_id] = f"[{source_id}] {chunk.text}"
    runtime.context.trace.add("tool", "auditor_agent", "advise", input="Meta's recommendations for each kind of alert",
                              output=f"{len(passages)} passages: {', '.join(passages)}", ok=True)
    return {"guidance": "\n\n".join(passages.values())}


def missing_alerts(text: str, alerts: list[tuple[str, str]]) -> list[str]:
    """Alerts of the ad sets that the LLM did not mention: a report must not hide a problem."""
    def plain(value: str) -> str:
        return " ".join(re.sub(r"[\u2010-\u2015\u2212-]", " - ", value).lower().split())

    return [alert for _, alert in alerts if plain(alert.split(":")[0]) not in plain(text)]


def report(state: AuditState, runtime: Runtime[TurnContext]) -> dict:
    alerts = "\n".join(f"- {text}" for _, text in state["alerts"]) or "- none"
    strengths = "\n".join(f"- {text}" for text in state["strengths"]) or "- none"
    prompt = (f"Request: {state['focus']}\n\nMetrics of the last 7 days {state['metrics_text']}\n\n"
              f"Alerts:\n{alerts}\n\nWorks well:\n{strengths}\n\nMeta's recommendations:\n{state['guidance'] or 'none needed'}")
    reply = call_llm(runtime.context, "auditor_agent", [SystemMessage(AUDIT_PROMPT), HumanMessage(prompt)], reasoning_effort=AUDIT_REASONING_EFFORT)
    text = clean_text(str(reply.content))
    if missing := missing_alerts(text, state["alerts"]):
        runtime.context.trace.add("guardrail", "auditor_agent", "missing alerts added", output="\n".join(missing))
        source_id = state["metrics_text"].split("]")[0] + "]"
        text += "\n\n**Also flagged**\n" + "\n".join(f"- {alert} {source_id}" for alert in missing)
    return {"report": text}


@lru_cache(maxsize=1)
def build_auditor():
    graph = StateGraph(AuditState, context_schema=TurnContext)
    graph.add_sequence([("measure", measure), ("detect", detect), ("advise", advise), ("report", report)])
    graph.add_edge(START, "measure")
    graph.add_edge("report", END)
    return graph.compile(name="auditor_agent", checkpointer=False)


def audit_campaigns(ctx: TurnContext, focus: str) -> tuple[str, bool]:
    """Executor used by the single agent (as a tool) and by the orchestrator (as a specialist)."""
    text = build_auditor().invoke({"focus": focus}, context=ctx.for_sub_agent())["report"]
    return text, bool(text)
