"""Read-only access to the SQL database. The SQL is written by an LLM, so it is never trusted.

Three independent protections:
1. the query is parsed: exactly one SELECT statement is accepted;
2. the file is opened in read-only mode;
3. SQLite asks an authorizer before every operation: anything but reading is denied.
"""

import sqlite3
import time
from functools import lru_cache

import sqlglot
from sqlglot import exp

from agentic.config import DB_PATH, SCHEMA_PATH, SQL_MAX_ROWS, SQL_TIMEOUT_S

ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
TABLES = ("campaigns", "ad_sets", "daily_performance")


class UnsafeQuery(ValueError):
    """The query is not a single read-only SELECT."""


def check_query(sql: str) -> str:
    """Return the query if it is one SELECT statement, or raise UnsafeQuery."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="sqlite") if s is not None]
    except sqlglot.errors.SqlglotError as error:
        raise UnsafeQuery(f"SQL syntax error: {str(error).splitlines()[0]}") from error
    if len(statements) != 1:
        raise UnsafeQuery("Exactly one SQL statement is allowed.")
    if not isinstance(statements[0], (exp.Select, exp.SetOperation)):
        raise UnsafeQuery("Only SELECT queries are allowed: the database is read-only.")
    return sql.strip().rstrip(";")


def run_query(sql: str) -> tuple[list[str], list[tuple], bool]:
    """Run a checked SELECT. Returns the column names, the rows, and whether rows were cut."""
    sql = check_query(sql)
    if not DB_PATH.exists():
        raise RuntimeError("The database does not exist yet. Create it with:  python db/create_database.py")
    connection = sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True)
    try:
        connection.set_authorizer(
            lambda action, *_: sqlite3.SQLITE_OK if action in ALLOWED_ACTIONS else sqlite3.SQLITE_DENY
        )
        deadline = time.monotonic() + SQL_TIMEOUT_S
        connection.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)  # stops endless queries
        cursor = connection.execute(sql)
        rows = cursor.fetchmany(SQL_MAX_ROWS + 1)
        return [c[0] for c in cursor.description], rows[:SQL_MAX_ROWS], len(rows) > SQL_MAX_ROWS
    finally:
        connection.close()


def format_rows(columns: list[str], rows: list[tuple]) -> str:
    """Write the rows as a compact text table for the LLM."""
    def cell(value) -> str:
        return "NULL" if value is None else f"{value:.2f}" if isinstance(value, float) else str(value)

    return "\n".join([" | ".join(columns)] + [" | ".join(cell(v) for v in row) for row in rows])


@lru_cache(maxsize=1)
def data_period() -> tuple[str, str]:
    """First and last day of the results."""
    return run_query("SELECT MIN(date), MAX(date) FROM daily_performance")[1][0]


@lru_cache(maxsize=1)
def describe_schema() -> str:
    """The table definitions and the period covered, given to the LLM that writes the SQL."""
    schema = SCHEMA_PATH.read_text(encoding="utf-8").split("CREATE INDEX")[0].strip()
    _, names, _ = run_query("SELECT name FROM campaigns ORDER BY campaign_id")
    return (
        f"{schema}\n-- Data available from {data_period()[0]} to {data_period()[1]} (the last day is 'today' for the data).\n"
        f"-- Campaign names: {', '.join(n[0] for n in names)}"
    )
