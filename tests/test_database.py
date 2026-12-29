"""SQL source: the data is coherent, joins and aggregations work, and nothing can be written."""

import sqlite3

import pytest

from agentic.config import DB_PATH, SQL_MAX_ROWS
from agentic.context import TurnContext
from agentic.database import UnsafeQuery, describe_schema, run_query
from agentic.tools import query_database


def test_foreign_keys_are_valid():
    connection = sqlite3.connect(DB_PATH)
    assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert len(connection.execute("PRAGMA foreign_key_list(ad_sets)").fetchall()) == 1
    connection.close()


def test_daily_spend_respects_the_175_percent_rule():
    _, rows, _ = run_query("SELECT COUNT(*) FROM daily_performance JOIN ad_sets USING (ad_set_id) WHERE spend_usd > 1.75 * daily_budget_usd")
    assert rows == [(0,)]


def test_join_filter_and_aggregation():
    _, rows, _ = run_query("""
        SELECT c.name, SUM(p.revenue_usd) / SUM(p.spend_usd) AS roas
        FROM campaigns c JOIN ad_sets a USING (campaign_id) JOIN daily_performance p USING (ad_set_id)
        WHERE p.date BETWEEN '2026-11-01' AND '2026-11-30' AND c.objective = 'Sales' GROUP BY c.name ORDER BY roas DESC""")
    assert rows[0][0] == "Black Friday 2026"
    assert rows[0][1] == pytest.approx(6.68, abs=0.01)


@pytest.mark.parametrize("sql", [
    "DELETE FROM campaigns",
    "UPDATE campaigns SET status = 'Paused'",
    "DROP TABLE campaigns",
    "INSERT INTO campaigns (name) VALUES ('x')",
    "SELECT 1; DELETE FROM campaigns",
    "PRAGMA writable_schema = 1",
    "ATTACH DATABASE 'other.db' AS other",
    "WITH x AS (SELECT 1) DELETE FROM campaigns",
    "not sql at all",
])
def test_everything_but_one_select_is_refused(sql):
    with pytest.raises(UnsafeQuery):
        run_query(sql)


def test_the_connection_itself_is_read_only(monkeypatch):
    """Even if the parser were fooled, SQLite would refuse to write."""
    monkeypatch.setattr("agentic.database.check_query", lambda sql: sql)
    with pytest.raises(sqlite3.DatabaseError):
        run_query("DELETE FROM campaigns")


def test_endless_query_is_stopped(monkeypatch):
    monkeypatch.setattr("agentic.database.SQL_TIMEOUT_S", 0.2)
    with pytest.raises(sqlite3.OperationalError):
        run_query("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT MAX(i) FROM n")


def test_long_results_are_cut():
    _, rows, truncated = run_query("SELECT * FROM daily_performance")
    assert len(rows) == SQL_MAX_ROWS and truncated


def test_errors_and_empty_results_are_explained_to_the_agent():
    ctx = TurnContext()
    assert "no such column" in query_database(ctx, "SELECT budget FROM campaigns")[0]
    assert "no data" in query_database(ctx, "SELECT name FROM campaigns WHERE name = 'Unknown'")[0]
    assert "no data" in query_database(ctx, "SELECT SUM(spend_usd) FROM daily_performance WHERE date > '2030-01-01'")[0]
    assert ctx.evidence.all() == []


def test_schema_gives_the_period_and_the_names():
    assert "2026-10-01 to 2026-12-20" in describe_schema() and "Black Friday 2026" in describe_schema()
