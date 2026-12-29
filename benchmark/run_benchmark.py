"""Run the systems on the common questions and save every answer in benchmark/results/runs.json.

    python -m benchmark.run_benchmark                      classic + agentic (the before/after comparison)
    python -m benchmark.run_benchmark --systems multi      multi-agent architecture (bonus)

The free Groq quota is 100 calls per day and per model. Every answer is saved at once and never run twice:
when the quota is used up, run the same command again later and it continues where it stopped.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from agentic.config import MAIN_MODEL
from agentic.graph import Assistant
from agentic.llm import QuotaExceeded
from benchmark.classic import ask_classic
from benchmark.questions import load_questions
from src.embedder import get_model

RESULTS = Path(__file__).resolve().parent / "results"
RUNS_FILE = RESULTS / "runs.json"

# system -> (question ids, how to build it). The auditor is off: only the three required sources are compared.
SYSTEMS = {
    "classic": (("docs", "multi"), lambda: ask_classic),
    "agentic_docs": (("docs",), lambda: Assistant("single", sources=("documents",), auditor=False).ask),
    "agentic": (("multi",), lambda: Assistant("single", auditor=False).ask),
    "multi": (("multi",), lambda: Assistant("multi", auditor=False).ask),
}


def load_runs() -> dict:
    return json.loads(RUNS_FILE.read_text(encoding="utf-8")) if RUNS_FILE.exists() else {}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--systems", nargs="+", choices=SYSTEMS, default=["classic", "agentic_docs", "agentic"])
    args = parser.parse_args()

    RESULTS.mkdir(exist_ok=True)
    runs, questions = load_runs(), load_questions()
    get_model().encode("warm-up")  # the loading time of the embedding model is not measured
    for system in args.systems:
        prefixes, build = SYSTEMS[system]
        ask = None
        for q in questions:
            key = f"{system}|{q['id']}"
            if key in runs or not q["id"].startswith(prefixes):
                continue
            ask = ask or build()
            start = time.perf_counter()
            try:
                result = ask(q["question"], **({} if system == "classic" else {"model": MAIN_MODEL, "allow_fallback": False}))
            except QuotaExceeded as error:
                result = {"status": "error", "answer": str(error)}
            if result["status"] == "error":
                print(f"STOP at {key}: {result['answer'][:300]}\nRun the same command again later to continue.", flush=True)
                sys.exit(1)
            runs[key] = {"system": system, "question_id": q["id"], "time": datetime.now().isoformat(timespec="seconds"), "model": MAIN_MODEL, **result}
            RUNS_FILE.write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
            m = result["metrics"]
            print(f"{key:<24} {result['status']:<12} {m['latency_s']:>6}s (+{m['quota_wait_s']}s quota) {m['llm_calls']} calls "
                  f"{m['input_tokens']}+{m['output_tokens']} tokens, total {time.perf_counter() - start:.0f}s", flush=True)
    print("Done.")


if __name__ == "__main__":
    main()
