"""Build the tables and charts of the comparison from runs.json and grades.json.

    python -m benchmark.report      -> benchmark/results/summary.md and benchmark/results/*.png
"""

import json
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from benchmark.judge import GRADES_FILE
from benchmark.questions import load_questions
from benchmark.run_benchmark import RESULTS, load_runs

# One color per system, the same in every chart (palette checked for color blindness)
SYSTEMS = {
    "classic": ("Classic RAG", "#257de0"),
    "agentic_docs": ("Agentic RAG, documents only", "#f47230"),
    "agentic": ("Agentic RAG, 3 sources (single agent)", "#00b894"),
    "multi": ("Agentic RAG, 3 sources (multi-agent)", "#f2a600"),
}
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
COMPARISONS = {
    "docs": ("Same source for both: 6 questions on the documents", ["classic", "agentic_docs"]),
    "multi": ("Added value of SQL and Web: 6 questions outside the documents", ["classic", "agentic", "multi"]),
}


def mean(values) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def aggregate(runs: dict, grades: dict, system: str, prefix: str) -> dict | None:
    keys = [k for k in runs if k.startswith(f"{system}|{prefix}")]
    if not keys:
        return None
    metric = lambda name: [runs[k]["metrics"][name] for k in keys]
    graded = [grades[k] for k in keys if k in grades]
    return {
        "n": len(keys),
        "correctness": mean(g["correctness"] for g in graded), "relevance": mean(g["relevance"] for g in graded),
        "facts": 100 * mean(g["facts"] for g in graded), "hallucinations": sum(len(g["hallucinations"]) for g in graded),
        "latency": mean(metric("latency_s")), "calls": mean(metric("llm_calls")),
        "input": sum(metric("input_tokens")), "output": sum(metric("output_tokens")),
        "tokens": mean(a + b for a, b in zip(metric("input_tokens"), metric("output_tokens"))),
    }


def summary_table(rows: dict[str, dict]) -> list[str]:
    lines = ["| System | Questions | Correctness /5 | Relevance /5 | Expected facts | Hallucinated claims | Time per question | "
             "LLM calls per question | Tokens per question | Total tokens (input + output) |", "|---|---|---|---|---|---|---|---|---|---|"]
    for system, r in rows.items():
        lines.append(f"| {SYSTEMS[system][0]} | {r['n']} | {r['correctness']:.1f} | {r['relevance']:.1f} | {r['facts']:.0f}% | {r['hallucinations']} | "
                     f"{r['latency']:.1f} s | {r['calls']:.1f} | {r['tokens']:,.0f} | {r['input']:,} + {r['output']:,} |")
    return lines


def bar_panels(rows: dict[str, dict], title: str, path) -> None:
    """One small panel per measure: they have different units, so they never share an axis."""
    panels = [("correctness", "Correctness (judge, /5)", "{:.1f}", 5), ("facts", "Expected facts found (%)", "{:.0f}", 100),
              ("latency", "Time per question (s)", "{:.1f}", None), ("tokens", "Tokens per question", "{:,.0f}", None),
              ("calls", "LLM calls per question", "{:.1f}", None)]
    fig, axes = plt.subplots(1, len(panels), figsize=(13, 1.5 + 0.55 * len(rows)))
    for ax, (key, label, template, limit) in zip(axes, panels):
        values = [r[key] for r in rows.values()]
        ax.barh(range(len(rows)), values, height=0.5, color=[SYSTEMS[s][1] for s in rows])
        top = limit or max(values) or 1
        for i, v in enumerate(values):
            ax.text(v + top * 0.03, i, template.format(v), va="center", fontsize=10, color=INK)
        ax.set_xlim(0, top * 1.28)
        ax.set_ylim(len(rows) - 0.5, -0.5)
        ax.set_title(label, fontsize=9.5, color=MUTED, loc="left")
        ax.set_xticks([])
        ax.set_yticks([])
        for side in ("top", "right", "bottom"):
            ax.spines[side].set_visible(False)
        ax.spines["left"].set_color(MUTED)
    fig.suptitle(title, x=0.01, ha="left", fontsize=13, color=INK)
    handles = [plt.Rectangle((0, 0), 1, 1, color=SYSTEMS[s][1]) for s in rows]
    fig.legend(handles, [SYSTEMS[s][0] for s in rows], loc="lower left", ncol=len(rows), frameon=False, fontsize=9.5, labelcolor=INK)
    fig.tight_layout(rect=(0, 0.13, 1, 0.97))
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def per_question_chart(runs: dict, grades: dict, path) -> None:
    """Correctness of each question: shows where the agent wins and where it does not."""
    questions = load_questions()
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.2), sharey=True)
    for ax, (prefix, (title, systems)) in zip(axes, COMPARISONS.items()):
        ids = [q for q in questions if q["id"].startswith(prefix)]
        systems = [s for s in systems if any(k.startswith(f"{s}|{prefix}") for k in runs)]
        width = 0.8 / len(systems)
        for j, system in enumerate(systems):
            for i, q in enumerate(ids):
                grade = grades.get(f"{system}|{q['id']}")
                if grade is None:
                    continue
                x = i + (j - (len(systems) - 1) / 2) * width
                ax.bar(x, grade["correctness"], width=width * 0.86, color=SYSTEMS[system][1], label=SYSTEMS[system][0] if i == 0 else None)
                ax.text(x, grade["correctness"] + 0.08, f"{grade['correctness']:g}", ha="center", fontsize=9, color=INK)
        ax.set_xticks(range(len(ids)), [f"{q['id']}\n{q['type'].replace(' + ', ' +' + chr(10))}" for q in ids], fontsize=8.5, color=MUTED)
        ax.set_ylim(0, 5.6)
        ax.set_yticks(range(6))
        ax.tick_params(length=0, colors=MUTED)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.set_title(title, fontsize=10.5, color=INK, loc="left", pad=30)
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=len(systems), frameon=False, fontsize=8, labelcolor=INK,
                  borderaxespad=0, columnspacing=1.0, handlelength=1.2)
    axes[0].set_ylabel("Correctness (judge, /5)", color=MUTED, fontsize=9.5)
    fig.tight_layout()
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    runs, grades = load_runs(), json.loads(GRADES_FILE.read_text(encoding="utf-8"))
    lines = ["# Benchmark: classic RAG vs agentic RAG", ""]
    for prefix, (title, systems) in COMPARISONS.items():
        rows = {s: r for s in systems if (r := aggregate(runs, grades, s, prefix))}
        lines += [f"## {title}", "", *summary_table(rows), "", f"![{title}](comparison_{prefix}.png)", ""]
        bar_panels(rows, title, RESULTS / f"comparison_{prefix}.png")
    per_question_chart(runs, grades, RESULTS / "per_question.png")
    lines += ["## Each question", "", "![Correctness of each question](per_question.png)", "",
              "| Question | Type | System | Status | Correctness | Relevance | Facts | Hallucinated claims | Time | Calls | Tokens |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for q in load_questions():
        for system in SYSTEMS:
            if (key := f"{system}|{q['id']}") in runs and key in grades:
                m, g = runs[key]["metrics"], grades[key]
                lines.append(f"| {q['question']} | {q['type']} | {SYSTEMS[system][0]} | {runs[key]['status']} | {g['correctness']} | {g['relevance']} | "
                             f"{g['facts']:.0%} | {len(g['hallucinations'])} | {m['latency_s']} s | {m['llm_calls']} | {m['input_tokens'] + m['output_tokens']:,} |")
    (RESULTS / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
