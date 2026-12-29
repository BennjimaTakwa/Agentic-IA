"""Create and fill the SQL database db/meta_ads.db (SQLite).

    python db/create_database.py

The data is synthetic but follows realistic rules (weekday effect, Black Friday peak, daily spend
kept under 175% of the budget). The random seed is fixed: every run gives exactly the same database.
"""

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DB_DIR = Path(__file__).resolve().parent
DB_PATH = DB_DIR / "meta_ads.db"
FIRST_DAY, LAST_DAY = date(2026, 10, 1), date(2026, 12, 20)

# id, name, objective, bid strategy, control value, status, start, end
CAMPAIGNS = [
    (1, "Always-on Catalog Sales", "Sales", "ROAS goal", 3.0, "Active", "2026-10-01", None),
    (2, "Autumn Collection Launch", "Sales", "Cost per result goal", 14.0, "Completed", "2026-10-05", "2026-11-15"),
    (3, "Cart Abandoners Retargeting", "Sales", "Bid cap", 9.0, "Active", "2026-10-01", None),
    (4, "Black Friday 2026", "Sales", "Highest volume", None, "Completed", "2026-11-20", "2026-11-30"),
    (5, "Christmas Gifts", "Sales", "Cost per result goal", 16.0, "Active", "2026-12-01", None),
    (6, "Newsletter Leads", "Leads", "Highest volume", None, "Active", "2026-10-10", None),
    (7, "Blog Traffic", "Traffic", "Highest volume", None, "Paused", "2026-10-01", "2026-11-30"),
    (8, "Brand Awareness Reels", "Awareness", "Highest volume", None, "Active", "2026-11-01", None),
]

# id, campaign, name, audience, placement, daily budget, last significant edit,
# then the simulation settings: CPM ($), click rate, conversion rate per click, average order ($)
AD_SETS = [
    (1, 1, "Catalog - Advantage+", "Advantage+ audience", "Advantage+ placements", 150, "2026-10-01", 9.5, 0.019, 0.034, 52),
    (2, 1, "Catalog - Lookalike buyers", "Lookalike", "Feed", 80, "2026-11-03", 11.0, 0.017, 0.030, 50),
    (3, 1, "Catalog - Interests decor", "Interests", "Feed", 40, "2026-10-01", 12.0, 0.013, 0.019, 47),
    (4, 2, "Autumn - Advantage+", "Advantage+ audience", "Advantage+ placements", 120, "2026-10-05", 9.0, 0.021, 0.036, 58),
    (5, 2, "Autumn - Reels", "Interests", "Reels", 50, "2026-10-19", 7.0, 0.011, 0.024, 55),
    (6, 3, "Retargeting - Cart 7 days", "Retargeting", "Feed", 45, "2026-10-01", 16.0, 0.034, 0.068, 61),
    (7, 3, "Retargeting - Cart 30 days", "Retargeting", "Stories", 30, "2026-12-08", 14.0, 0.021, 0.036, 57),
    (8, 4, "Black Friday - Advantage+", "Advantage+ audience", "Advantage+ placements", 400, "2026-11-20", 13.5, 0.027, 0.048, 63),
    (9, 4, "Black Friday - Past buyers", "Retargeting", "Feed", 150, "2026-11-20", 18.0, 0.038, 0.066, 69),
    (10, 4, "Black Friday - Stories", "Lookalike", "Stories", 100, "2026-11-24", 11.0, 0.014, 0.026, 54),
    (11, 5, "Christmas - Advantage+", "Advantage+ audience", "Advantage+ placements", 200, "2026-12-01", 11.5, 0.022, 0.037, 59),
    (12, 5, "Christmas - Lookalike gifts", "Lookalike", "Feed", 60, "2026-12-10", 13.0, 0.016, 0.024, 56),
    (13, 6, "Leads - Advantage+", "Advantage+ audience", "Advantage+ placements", 60, "2026-10-10", 8.5, 0.016, 0.150, 0),
    (14, 6, "Leads - Interests decor", "Interests", "Feed", 25, "2026-11-16", 10.0, 0.012, 0.095, 0),
    (15, 7, "Blog - Interests decor", "Interests", "Feed", 30, "2026-10-01", 6.0, 0.028, 0.0, 0),
    (16, 8, "Awareness - Reels", "Advantage+ audience", "Reels", 70, "2026-11-01", 3.8, 0.004, 0.0, 0),
]

WEEKDAY_EFFECT = [0.96, 0.95, 0.98, 1.00, 1.04, 1.06, 1.08]  # Monday ... Sunday (conversion rate)


def simulate_day(rng: random.Random, day: date, budget: float, cpm: float, ctr: float, cvr: float, order: float):
    """One day of results for an ad set."""
    black_friday = date(2026, 11, 26) <= day <= date(2026, 11, 30)
    spend = budget * min(rng.gauss(1.35 if black_friday else 0.97, 0.10), 1.74)  # Meta never exceeds 175%
    spend = max(spend, budget * 0.5)
    cpm *= rng.gauss(1.45 if black_friday else 1.0, 0.07)  # more competition in the auction
    impressions = round(spend / cpm * 1000)
    clicks = round(impressions * ctr * rng.gauss(1.15 if black_friday else 1.0, 0.08))
    rate = cvr * WEEKDAY_EFFECT[day.weekday()] * (1.40 if black_friday else 1.0)
    conversions = sum(rng.random() < rate for _ in range(clicks))
    revenue = sum(max(rng.gauss(order, order * 0.25), 8) for _ in range(conversions)) if order else 0
    return impressions, clicks, round(spend, 2), conversions, round(revenue, 2)


def create_database(path: Path = DB_PATH) -> Path:
    rng = random.Random(2026)
    path.unlink(missing_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript((DB_DIR / "schema.sql").read_text(encoding="utf-8"))
    connection.executemany("INSERT INTO campaigns VALUES (?, ?, ?, ?, ?, ?, ?, ?)", CAMPAIGNS)
    connection.executemany("INSERT INTO ad_sets VALUES (?, ?, ?, ?, ?, ?, ?)", [a[:7] for a in AD_SETS])

    periods = {c[0]: (date.fromisoformat(c[6]), date.fromisoformat(c[7]) if c[7] else LAST_DAY) for c in CAMPAIGNS}
    for ad_set_id, campaign_id, _, _, _, budget, _, cpm, ctr, cvr, order in AD_SETS:
        day, end = periods[campaign_id]
        while day <= end:
            row = simulate_day(rng, day, budget, cpm, ctr, cvr, order)
            connection.execute("INSERT INTO daily_performance VALUES (?, ?, ?, ?, ?, ?, ?)", (ad_set_id, day.isoformat(), *row))
            day += timedelta(days=1)
    connection.commit()
    connection.close()
    return path


if __name__ == "__main__":
    path = create_database()
    with sqlite3.connect(path) as connection:
        for table in ("campaigns", "ad_sets", "daily_performance"):
            print(f"{table}: {connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]} rows")
    print(f"Database saved in {path}")
