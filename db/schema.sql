-- Campaign data of a fictional online store ("Olive & Co", home decoration).
-- 3 tables linked by foreign keys:  campaigns 1--n ad_sets 1--n daily_performance

CREATE TABLE campaigns (
    campaign_id    INTEGER PRIMARY KEY,
    name           TEXT NOT NULL UNIQUE,
    objective      TEXT NOT NULL CHECK (objective IN ('Sales', 'Leads', 'Traffic', 'Awareness')),
    bid_strategy   TEXT NOT NULL CHECK (bid_strategy IN ('Highest volume', 'Cost per result goal', 'Bid cap', 'ROAS goal')),
    control_value  REAL,           -- USD for 'Cost per result goal' and 'Bid cap', ratio for 'ROAS goal', NULL for 'Highest volume'
    status         TEXT NOT NULL CHECK (status IN ('Active', 'Paused', 'Completed')),
    start_date     TEXT NOT NULL,  -- YYYY-MM-DD
    end_date       TEXT            -- NULL while the campaign is running
);

CREATE TABLE ad_sets (
    ad_set_id              INTEGER PRIMARY KEY,
    campaign_id            INTEGER NOT NULL REFERENCES campaigns (campaign_id),
    name                   TEXT NOT NULL UNIQUE,
    audience               TEXT NOT NULL CHECK (audience IN ('Advantage+ audience', 'Lookalike', 'Interests', 'Retargeting')),
    placement              TEXT NOT NULL CHECK (placement IN ('Advantage+ placements', 'Feed', 'Reels', 'Stories')),
    daily_budget_usd       REAL NOT NULL CHECK (daily_budget_usd > 0),
    last_significant_edit  TEXT NOT NULL   -- YYYY-MM-DD, restarts the learning phase (this day is day 1 of 7)
);

CREATE TABLE daily_performance (
    ad_set_id    INTEGER NOT NULL REFERENCES ad_sets (ad_set_id),
    date         TEXT NOT NULL,        -- YYYY-MM-DD
    impressions  INTEGER NOT NULL,
    clicks       INTEGER NOT NULL,
    spend_usd    REAL NOT NULL,
    conversions  INTEGER NOT NULL,     -- purchases for Sales campaigns, leads for Leads campaigns, 0 otherwise
    revenue_usd  REAL NOT NULL,        -- only Sales campaigns generate revenue
    PRIMARY KEY (ad_set_id, date)
);

CREATE INDEX idx_performance_date ON daily_performance (date);
CREATE INDEX idx_ad_sets_campaign ON ad_sets (campaign_id);
