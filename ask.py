"""Ask one question from the terminal and see every step.

    python ask.py "Which campaign had the best ROAS in November 2026?"
    python ask.py --multi "..."      multi-agent architecture
    python ask.py --small "..."      gpt-oss-20b (separate daily quota, useful for tests)
"""

import argparse
import sys

from agentic.config import FALLBACK_MODEL, MAIN_MODEL
from agentic.graph import Assistant


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("questions", nargs="+", help="several questions = one conversation")
    parser.add_argument("--multi", action="store_true")
    parser.add_argument("--small", action="store_true")
    args = parser.parse_args()
    assistant = Assistant("multi" if args.multi else "single")
    for question in args.questions:
        print(f"\n=== {question}")
        for update in assistant.stream(question, "terminal", model=FALLBACK_MODEL if args.small else MAIN_MODEL):
            for e in update.get("events", []):
                detail = e.get("input") or ", ".join(f"{c['name']}({next(iter(c['args'].values()), '')})" for c in e.get("tool_calls", []))
                print(f"  {e['at_s']:>6}s {e['kind']:<10} {e['actor']:<15} {e['name'][:28]:<28} {(detail or e.get('output', ''))[:170]!r}")
        result = update["result"]
        print(f"\n[{result['status']}] {result['answer']}\n")
        for s in result["sources"]:
            print(f"  [{s['id']}] {s['title']} {s['url'] or s['detail'][:150]}")
        print("  warnings:", result["warnings"], "\n  metrics:", result["metrics"])


if __name__ == "__main__":
    main()
