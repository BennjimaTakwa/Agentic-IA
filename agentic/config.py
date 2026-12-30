"""Settings of the agentic layer. The RAG settings (chunks, embeddings, top-k) stay in src/config.py."""

from src.config import LLM_MODEL, LLM_REASONING_EFFORT, LLM_TEMPERATURE, PROJECT_ROOT

# --- Models (all on Groq, one free API key) ---
MAIN_MODEL = LLM_MODEL  # same model as the classic RAG, so that the comparison is fair
FALLBACK_MODEL = "openai/gpt-oss-20b"  # used by the app when the daily quota of the main model is used up
JUDGE_MODEL = "qwen/qwen3.8-27b"  # another model family, to grade the benchmark answers
GUARD_MODEL = "meta-llama/llama-prompt-guard-2-86m"  # detects prompt injections
TEMPERATURE = LLM_TEMPERATURE
REASONING_EFFORT = LLM_REASONING_EFFORT
AUDIT_REASONING_EFFORT = "low"  # the audit is already computed: with more reasoning, the report was cut by the token limit
MAX_OUTPUT_TOKENS = 2000  # reasoning + answer of one call (Groq counts it in the 8,000 tokens/minute limit)

# --- Limits ---
MAX_AGENT_STEPS = 6  # LLM decisions per question; the last one must be an answer, without tools
MAX_SPECIALIST_STEPS = 3  # the same limit for each specialist of the multi-agent architecture
MAX_TOOL_CALLS_PER_STEP = 4
MAX_REVISIONS = 2  # how many times the reflection can send an answer back (the LLM review itself runs once per question)
MEMORY_TURNS = 3  # previous questions/answers given to the LLM
MEMORY_ANSWER_CHARS = 1200
MAX_QUOTA_WAIT_S = 65  # a longer wait means that the daily quota is used up
LLM_TIMEOUT_S = 60

# --- SQL ---
DB_PATH = PROJECT_ROOT / "db" / "meta_ads.db"
SCHEMA_PATH = PROJECT_ROOT / "db" / "schema.sql"
SQL_MAX_ROWS = 30
SQL_TIMEOUT_S = 5

# --- Web ---
WEB_MAX_RESULTS = 5
WEB_TIMEOUT_S = 10
WEB_SNIPPET_CHARS = 400

# --- Guardrails ---
MAX_QUESTION_CHARS = 1000
INJECTION_THRESHOLD = 0.90

LOG_DIR = PROJECT_ROOT / "logs"

OUT_OF_SCOPE = (
    "This question is outside my scope. I can help with Meta ads (Facebook and Instagram), "
    "digital advertising, and the campaign results of the store."
)
