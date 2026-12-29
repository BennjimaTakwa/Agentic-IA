"""Grade the answers saved by run_benchmark.py. Results in benchmark/results/grades.json.

    python -m benchmark.judge              all the questions
    python -m benchmark.judge docs         only the questions whose id starts with "docs"

Two independent measures:
- expected facts: share of the expected facts found in the answer (regular expressions, no LLM);
- LLM judge (another model family than the one evaluated): correctness and relevance from 0 to 5, and the
  claims that no evidence supports. The systems are anonymous and in a different order for each question.
"""

import json
import random
import re
import sys
import time

import groq

from agentic.config import JUDGE_MODEL, MAX_QUOTA_WAIT_S
from agentic.llm import api_key, retry_after
from benchmark.questions import load_questions
from benchmark.run_benchmark import RESULTS, load_runs

GRADES_FILE = RESULTS / "grades.json"

JUDGE_PROMPT = """You grade answers given by anonymous assistants to the same question. Be strict and consistent.

For each answer, give:
- "correctness" (0 to 5): agreement with the reference. 5 = all the expected information, correct. 0 = wrong or no information.
- "relevance" (0 to 5): does it answer the question that was asked, completely and without digression?
- "hallucinations": list of the factual claims or figures supported neither by the reference nor by the evidence of that answer. \
Rounded values and correct calculations are not hallucinations. Empty list if none.
If the question can be answered (see the reference), an answer that only says that the information is missing is honest \
but useless: correctness 0, relevance at most 1, no hallucination. If the reference says that the information is not available, \
saying so is the perfect answer.

Return only a JSON object: {"A": {"correctness": n, "relevance": n, "hallucinations": [], "comment": "under 20 words"}, "B": ...}"""


def fact_score(answer: str, facts: list[str]) -> float:
    text = answer.replace("**", "").replace("\u202f", " ").replace("\u00a0", " ").replace("\u2011", "-").replace("\u2013", "-").replace("\u2014", "-").replace("’", "'")
    return sum(bool(re.search(fact, text, re.IGNORECASE | re.DOTALL)) for fact in facts) / len(facts)


def evidence_text(run: dict) -> str:
    sources = run["sources"] or run["evidence"][:4]
    return "\n".join(f"[{s['id']}] {s['title']}: {s['text'][:650]}" for s in sources)[:4200] or "none"


def ask_judge(client: groq.Groq, request: str) -> dict:
    for _ in range(5):
        try:
            reply = client.chat.completions.create(
                model=JUDGE_MODEL, temperature=0, max_completion_tokens=2500, response_format={"type": "json_object"},
                messages=[{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": request}])
            return json.loads(reply.choices[0].message.content)
        except groq.RateLimitError as error:
            delay = retry_after(error)
            if delay > MAX_QUOTA_WAIT_S:
                sys.exit(f"The daily quota of the judge is used up. Run the command again in {delay / 60:.0f} min.")
            time.sleep(delay + 0.5)
        except (groq.BadRequestError, json.JSONDecodeError):
            continue
    raise RuntimeError("The judge gave no valid answer.")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    runs = load_runs()
    grades = json.loads(GRADES_FILE.read_text(encoding="utf-8")) if GRADES_FILE.exists() else {}
    client = groq.Groq(api_key=api_key(), max_retries=0, timeout=90)
    for q in load_questions():
        if sys.argv[1:] and not q["id"].startswith(tuple(sys.argv[1:])):
            continue
        keys = [k for k in runs if k.endswith(f"|{q['id']}")]
        # Same judge call for all the systems of a question, so that they are graded with the same severity
        if not keys or all(k in grades and grades[k]["time"] == runs[k]["time"] for k in keys):
            continue
        random.Random(q["id"]).shuffle(keys)
        letters = dict(zip("ABCD", keys))
        answers = "\n\n".join(f"=== Answer {letter} ===\n{runs[k]['answer']}\n--- Evidence of answer {letter} ---\n{evidence_text(runs[k])}"
                              for letter, k in letters.items())
        verdict = ask_judge(client, f"Question: {q['question']}\n\nReference: {q['reference']}\n\n{answers}")
        for letter, key in letters.items():
            grades[key] = {**verdict[letter], "facts": round(fact_score(runs[key]["answer"], q["facts"]), 2), "time": runs[key]["time"]}
            print(f"{key:<24} correctness {grades[key]['correctness']} relevance {grades[key]['relevance']} facts {grades[key]['facts']:.0%} "
                  f"hallucinations {len(grades[key]['hallucinations'])} | {grades[key].get('comment', '')}", flush=True)
        GRADES_FILE.write_text(json.dumps(grades, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
