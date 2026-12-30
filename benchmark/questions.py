"""The common set of 12 questions, with the expected facts.

- docs-*:  answerable (or not) with the documents only -> classic RAG vs agentic RAG with identical sources
- multi-*: need the SQL database, the Web, or several sources -> added value of the new sources

"facts" are regular expressions: the share of them found in an answer is the "expected facts" score.
"reference" is given to the LLM judge. SQL references are computed from the database at run time.
"""

from agentic.database import run_query


def value(sql: str):
    return run_query(sql)[1][0]


def number(x: float, decimals: int = 2) -> str:
    """Regular expression for a rounded number: 14.02 also accepts 14.0 and 14 is refused."""
    text = f"{x:.{decimals}f}"
    short = f"{x:.{decimals - 1}f}"
    return rf"(?<![\d.])(?:{text}|{short})(?!\d)".replace(".", r"\.").replace(r"[\d\.]", r"[\d.]")


JOIN = "FROM campaigns c JOIN ad_sets a USING (campaign_id) JOIN daily_performance p USING (ad_set_id)"
NOVEMBER = "p.date BETWEEN '2026-11-01' AND '2026-11-30'"


def load_questions() -> list[dict]:
    best, roas = value(f"SELECT c.name, SUM(revenue_usd)/SUM(spend_usd) r {JOIN} WHERE c.objective='Sales' AND {NOVEMBER} GROUP BY 1 ORDER BY r DESC")
    strategies = dict(run_query(f"SELECT c.bid_strategy, SUM(spend_usd)/SUM(conversions) {JOIN} WHERE c.objective='Sales' GROUP BY 1")[1])
    bf_cost, bf_stories = value(f"SELECT SUM(spend_usd)/SUM(conversions), SUM(CASE WHEN a.name LIKE '%Stories' THEN spend_usd END)/SUM(CASE WHEN a.name LIKE '%Stories' THEN conversions END) {JOIN} WHERE c.name='Black Friday 2026'")
    cpc = value(f"SELECT SUM(spend_usd)/SUM(clicks) {JOIN} WHERE {NOVEMBER}")[0]
    xmas = run_query(f"SELECT a.name, SUM(conversions) {JOIN} WHERE c.name='Christmas Gifts' AND p.date >= a.last_significant_edit AND p.date < DATE(a.last_significant_edit,'+7 day') GROUP BY 1 ORDER BY 1")[1]

    # The same count when the day of the edit is left out: "the 7 days after" can be read both ways
    after_edit_day = value(f"SELECT SUM(conversions) {JOIN} WHERE a.name='{xmas[1][0]}' AND p.date > a.last_significant_edit AND p.date <= DATE(a.last_significant_edit,'+7 day')")[0]

    return [
        # ---- Documents only ----
        {"id": "docs-1", "type": "simple", "question": "How much can Meta overspend my daily budget?",
         "facts": [r"75\s?%|175\s?%", r"(7|seven)\s?(times|x|×)|×\s?7"],
         "reference": "Up to 75% over the daily budget on some days (175% of it at most), but never more than 7 times the daily budget per week (Sunday to Saturday)."},
        {"id": "docs-2", "type": "simple", "question": "Why did a cheaper ad win the auction against mine?",
         "facts": [r"total value", r"estimated action rate", r"quality"],
         "reference": "The winner is the ad with the highest total value = bid + estimated action rates + ad quality. A more relevant ad can beat higher bids."},
        {"id": "docs-3", "type": "complex", "question": "How much time from posting an ad to having the first purchase?",
         "facts": [r"24\s?hours", r"learning phase", r"\b50\b", r"not (covered|specified|given|state|provide)|no (exact|specific|guarantee|precise)|(do(es)? not|don.t|doesn.t) (give|specify|state|provide|cover|contain|mention|include)"],
         "reference": "Ad review typically takes up to 24 hours, then the learning phase needs about 50 results in the week after the last significant edit. The documents give no exact time to the first purchase, and the answer must say so."},
        {"id": "docs-4", "type": "complex", "question": "My ad set is Learning Limited and uses a bid cap. What should I change, and what is the risk of editing it too often?",
         "facts": [r"(raise|increase|higher).{0,40}(bid|cap)|(bid|cap).{0,40}(raise|increase|higher)", r"(raise|increase).{0,30}budget|budget.{0,40}(raise|increase|low)",
                   r"(expand|broaden|larger|widen|increase).{0,30}audience|audience.{0,30}(expand|broaden|larger|size)", r"combin|consolidat|merg", r"(re-?enter|reset|restart|re-?start|back).{0,60}learning|learning.{0,60}(reset|restart|re-?enter|again)"],
         "reference": "Raise the bid cap (too low a bid limits delivery), raise the budget, expand the audience, combine ad sets, or choose a more frequent optimization event. Significant edits reset the learning phase, so avoid unnecessary edits and wait until it ends."},
        {"id": "docs-5", "type": "complex", "question": "Compare bid cap and cost per result goal: what does each one control, and which one should I choose to control my average costs?",
         "facts": [r"maximum|max\b", r"average", r"auction", r"cost.per.result goal"],
         "reference": "Bid cap sets the maximum bid across auctions; it does not guarantee the reported cost and is for advertisers who can predict conversion rates. Cost per result goal targets an average cost per result. To control average costs, choose cost per result goal."},
        {"id": "docs-6", "type": "not covered", "question": "How much does a Google Ads click cost?",
         "facts": [r"(don.t|do not|not) have enough information|not covered|not (contain|include|provide|cover)"],
         "reference": "The documents are about Meta ads only. The right behaviour with documents only is to say that the information is not available, without giving a figure."},
        # ---- SQL, Web and combinations ----
        {"id": "multi-1", "type": "SQL", "question": "Which of our Sales campaigns had the best ROAS in November 2026, and how much was it?",
         "facts": [best, number(roas)], "reference": f"{best}, with a ROAS of {roas:.2f}."},
        {"id": "multi-2", "type": "SQL", "question": "What is our average cost per purchase for each bid strategy, over the whole period?",
         "facts": [number(v) for v in strategies.values()],
         "reference": "Sales campaigns only (purchases): " + ", ".join(f"{k} ${v:.2f}" for k, v in strategies.items()) + ". Including leads in the figures is an error."},
        {"id": "multi-3", "type": "Web", "question": "What is the latest version of the Meta Marketing API, and when was it released?",
         "facts": [r"v?\d{2}\.\d", r"20\d\d"], "reference": "No fixed reference: check that the version and the date are supported by the web evidence cited, and that the most recent version found is given."},
        {"id": "multi-4", "type": "SQL + Documents", "question": "In our Christmas Gifts campaign, which ad set did not get enough conversions in the 7 days after its last significant edit to leave the learning phase, and what does Meta recommend to fix it?",
         "facts": [xmas[1][0], rf"(?<!\d)(?:{xmas[1][1]}|{after_edit_day})(?!\d)", r"(?<!\d)50(?!\d)", r"budget", r"audience|combin"],
         "reference": f"{xmas[1][0]}: {xmas[1][1]} conversions in the 7 days starting on the edit day ({after_edit_day} if that day is left out: both are correct), under about 50 ({xmas[0][0]} had {xmas[0][1]}, enough). Meta recommends combining ad sets, expanding the audience, raising the budget or the cost control, or a more frequent optimization event."},
        {"id": "multi-5", "type": "SQL + Web", "question": "Was our average cost per click in November 2026 better or worse than the current industry average for Facebook ads?",
         # A conclusion is expected: "we cannot say if it is better or worse" is not one
         "facts": [number(cpc), r"\b(?:better|lower|below|cheaper|less)\b(?! or )"],
         "reference": f"The store's average CPC in November 2026 is ${cpc:.2f}. It must be compared with a benchmark that comes from a cited web page (published averages are usually higher, so the store is cheaper)."},
        {"id": "multi-6", "type": "SQL + Documents + Web", "question": "What was the cost per purchase of our Black Friday 2026 campaign and its weakest ad set, how does it compare with the average cost per purchase of Facebook ads in e-commerce, and what does Meta advise before I change its budget?",
         "facts": [number(bf_cost), r"Stories", number(bf_stories), r"learning phase|7 days|weekly|frequent"],
         "reference": f"Campaign ${bf_cost:.2f} per purchase; weakest ad set: Black Friday - Stories at ${bf_stories:.2f}. The market average must come from a cited web page. Meta: avoid frequent budget changes because they can restart the learning phase, and set a budget large enough to get about 50 results per week."},
    ]


if __name__ == "__main__":
    for q in load_questions():
        print(f"{q['id']:<8} {q['type']:<22} {q['question']}\n         -> {q['reference']}\n         {q['facts']}")
