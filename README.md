# Meta Ads Copilot: an agentic, multi-source RAG

An assistant for Facebook and Instagram advertisers. It chooses by itself which sources a question needs, queries them,
combines the results, checks its own answer and shows its sources and every action.

It is the evolution of a classic RAG, [MetaAds_Assistant](https://github.com/BennjimaTakwa/MetaAds_Assistant):
the corpus and the retriever are reused without any change ([`src/`](src/), [`data/`](data/)), and an agentic layer is added ([`agentic/`](agentic/)).

| Source | Content | Tool |
|---|---|---|
| Documents | 26 official Meta Help Center articles (5 PDFs, 151 chunks) | retriever of the previous project (Chroma, `bge-small-en-v1.5`) |
| SQL | campaigns, ad sets and daily results of a **fictional** store (3 tables, 817 days of results) | `SELECT` written by the LLM, read-only |
| Web | news, versions, industry benchmarks | `ddgs` search (no API key), page links kept |

## Architecture

The same LangGraph graph serves both architectures; only the "tools" of the main agent change.

```mermaid
flowchart LR
    Q([Question]) --> G[guard_input<br/>length, prompt injection]
    G -- blocked --> F
    G --> A{{agent<br/>LLM decision}}
    A -- tool calls --> T[tools<br/>run in parallel]
    T -- observations --> A
    A -- draft --> R[reflect<br/>exact checks + LLM]
    R -- revise / search --> A
    R -- accept --> F[finalize<br/>citations, figures]
    F --> O([Answer + sources + trace])
```

- **Single agent** (main): the agent has the three tools `search_documents`, `query_database`, `search_web`.
- **Multi-agent** (alternative): the agent is an orchestrator, and its tools are three specialised agents (documents, SQL, Web),
  each with its own graph, prompt and tool.
- **Campaign auditor** (extra agent): `measure (SQL) -> detect (rules) -> advise (documents) -> report (LLM)`.
  The metrics come from a fixed SQL query and the alerts from Meta's published numeric rules
  (about 50 results in the week after an edit, daily budget of at least 5 times the cost goal...), so the diagnosis is complete and reproducible.
- **MCP server**: the three tools are also available to any MCP client.

| Requirement | Where |
|---|---|
| Dynamic choice and combination of tools | [`agentic/graph.py`](agentic/graph.py), [`agentic/prompts.py`](agentic/prompts.py) |
| Query reformulation | the tools explain each failure to the agent: [`agentic/tools.py`](agentic/tools.py) |
| Reflection | `reflect` node: exact rules (figures, citations), then an LLM review (once per question) |
| State and conversation memory | LangGraph state + checkpointer, one thread per conversation, last 3 turns sent to the LLM |
| Limits | 6 decisions per question, 3 per specialist, 4 calls per step, 2 corrections, timeouts |
| Errors | quota waits, model fallback, invalid tool calls, SQL errors, web failures: [`agentic/llm.py`](agentic/llm.py), [`agentic/execution.py`](agentic/execution.py) |
| Traceability | every decision, query, observation and check, in the app and in `logs/`: [`agentic/context.py`](agentic/context.py) |

### Guardrails

- **Input**: length limit, pattern rules (English and French) and Llama Prompt Guard 2 against prompt injections; out-of-scope questions are refused.
- **SQL**: the query is parsed and must be a single `SELECT`; the file is opened read-only; an SQLite authorizer denies everything but reading; 5 s timeout, 30 rows.
- **Web**: results are given as untrusted data, and pages that contain instructions for an AI are removed.
- **Output**: citations to sources that do not exist are removed, and figures not found in the sources are reported to the user.

## Installation

Requires Python 3.13 and a free [Groq API key](https://console.groq.com/keys).

```bash
git clone https://github.com/BennjimaTakwa/Agentic-IA.git
cd Agentic-IA
python -m venv .venv
.venv\Scripts\activate            # Windows   (macOS / Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env            # then write your key in .env   (macOS / Linux: cp)

python ingest.py                  # builds the document index (chroma_db/)
python db/create_database.py      # creates and fills db/meta_ads.db (already in the repository)
```

## Usage

```bash
streamlit run app.py                                                # interface
python ask.py "Which campaign had the best ROAS in November 2026?"  # terminal, with every step (--multi for the other architecture)
python mcp_server.py                                                # MCP server (stdio)
pytest                                                              # offline tests: no API call, no quota used
```

To use the MCP server from an MCP client, declare the command `<path>/.venv/Scripts/python.exe <path>/mcp_server.py`.

## Benchmark

12 common questions: 6 on the documents (same source for both systems) and 6 that need the database, the Web, or several sources.
Same LLM (`openai/gpt-oss-120b`), same settings, same retriever; the old code runs unchanged.

```bash
python -m benchmark.run_benchmark                    # classic and agentic RAG
python -m benchmark.run_benchmark --systems multi    # multi-agent architecture
python -m benchmark.judge                            # grades (expected facts + LLM judge from another model family)
python -m benchmark.report                           # tables and charts
```

The free quota is 100 calls per day and per model: the runner saves each answer and continues where it stopped.
The waiting time due to the quota is measured apart and is not counted in the latency.

### Results

Mean per question, one run per question. Quality is graded out of 5 by an LLM judge from another model family; "expected facts" is an exact check.

**Same source for both: 6 questions on the documents**

| System | Correctness | Expected facts | Time | LLM calls | Tokens |
|---|---|---|---|---|---|
| Classic RAG | 5.0 | 100% | 1.0 s | 1.0 | 2,025 |
| Agentic RAG, documents only | 4.8 | 70% | 4.0 s | 3.3 | 5,192 |

**Added value of SQL and the Web: 6 questions that the documents cannot answer alone**

| System | Correctness | Expected facts | Time | LLM calls | Tokens |
|---|---|---|---|---|---|
| Classic RAG | 0.0 | 14% | 1.0 s | 1.0 | 1,733 |
| Agentic RAG, 3 sources (single agent) | 4.3 | 96% | 4.9 s | 4.7 | 9,258 |

**Single agent or multi-agent: the same 6 questions**

| Architecture | Correctness | Expected facts | Time without the Web search itself | LLM calls | Tokens |
|---|---|---|---|---|---|
| Single agent | 4.3 | 96% | 3.2 s | 4.7 | 9,258 |
| Multi-agent | 3.5 | 84% | 11.8 s | 10.2 | 12,076 |

![Added value of SQL and the Web](benchmark/results/comparison_multi.png)

- On the documents alone, the agent brings no gain: it costs 2.6 times more tokens and takes 4 times longer for slightly less complete answers.
- The gain comes from the new sources: the classic RAG cannot answer these questions, and says so for 4 of the 6.
- The multi-agent architecture makes 2.2 times more LLM calls and fails on one question (cost per click against the market): a specialist found a market figure but did not report it. On the 5 others, both get 4.2 out of 5. The single agent is therefore the default.
- The LLM judge is not stable: it graded the same answers twice, and gave 4.8 then 4.3 to the single agent. Use the grades as an indication.

Runs that were stopped or invalid are kept in [discarded_runs.json](benchmark/results/discarded_runs.json) with the reason. The first run of the multi-agent cost per click question is there because of a bug, now fixed; the run counted above was made after the fix.
The definition of a purchase was added to the SQL instructions after this measurement. The fact check of the cost per click question was corrected too: it accepted "we cannot state whether our CPC was better or worse" as a conclusion. Every table and question is in [benchmark/results/summary.md](benchmark/results/summary.md),
and the 14 live functional tests are in [tests/functional_results.md](tests/functional_results.md).

## Project structure

```
├── data/, src/, ingest.py   # RAG of the previous project, unchanged
├── db/                      # schema.sql, create_database.py, meta_ads.db
├── agentic/
│   ├── graph.py             # main graph (both architectures), reflection, memory
│   ├── specialists.py       # documents, SQL and Web agents
│   ├── auditor.py           # campaign auditor agent
│   ├── tools.py, execution.py   # the three sources, parallel execution
│   ├── database.py          # read-only SQL
│   ├── guardrails.py        # input and output checks
│   ├── context.py           # evidence ([D1], [S1], [W1]) and trace of a question
│   └── llm.py, prompts.py, config.py
├── benchmark/               # questions, runner, judge, report, results/
├── tests/                   # offline tests with a scripted LLM
├── app.py, ask.py           # Streamlit interface, terminal
├── assets/, static/         # stylesheet, font and icon of the interface
└── mcp_server.py
```

The campaign data is synthetic. This project is not affiliated with Meta.
