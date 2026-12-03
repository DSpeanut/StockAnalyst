-- DuckDB schema. `filings` is the ingestion manifest: one row per SEC filing (keyed by accession).
CREATE TABLE IF NOT EXISTS filings (
    accession        VARCHAR PRIMARY KEY,
    ticker           VARCHAR NOT NULL,
    cik              BIGINT  NOT NULL,
    form             VARCHAR NOT NULL,      -- 8-K | 10-Q | 10-K
    filing_date      DATE,
    report_date      DATE,
    items            VARCHAR,               -- 8-K item codes, e.g. '2.02,9.01'
    primary_document VARCHAR,
    url              VARCHAR,
    local_path       VARCHAR,
    size_bytes       BIGINT,
    status           VARCHAR NOT NULL,      -- downloaded | failed
    error            VARCHAR,
    downloaded_at    TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_filings_ticker_form ON filings (ticker, form, filing_date);

-- Child tables point at filings.accession. They carry no REFERENCES clause: DuckDB enforces foreign keys, and
-- upsert_filing()'s INSERT OR REPLACE (delete + insert) would be rejected while child rows exist.
-- Ingestion replaces a filing's child rows in one go (delete by accession, then insert).

-- Exhibits fetched alongside an 8-K: Exhibit 99.1 is the press release, where earnings text and quotes live.
-- Stored next to the filing's primary document under data/raw/{cik}/{accession}/.
CREATE TABLE IF NOT EXISTS exhibits (
    accession  VARCHAR NOT NULL,            -- filings.accession
    exhibit_no VARCHAR NOT NULL,            -- '99.1'
    document   VARCHAR,
    url        VARCHAR,
    local_path VARCHAR,
    size_bytes BIGINT,
    status     VARCHAR NOT NULL,            -- downloaded | failed
    error      VARCHAR,
    PRIMARY KEY (accession, exhibit_no)
);

-- One row per parsed section of a filing. Text lives in the vector store; this keeps only metadata.
CREATE TABLE IF NOT EXISTS sections (
    accession   VARCHAR NOT NULL,           -- filings.accession
    section_id  VARCHAR NOT NULL,           -- '5.02' (8-K) | 'I-1', 'II-1A' (10-Q/10-K: part-item)
    part        VARCHAR,                    -- 'I', 'II'... (10-Q/10-K), NULL for 8-K
    item_code   VARCHAR NOT NULL,
    title       VARCHAR,
    char_count  INTEGER,
    table_count INTEGER,
    ord         INTEGER NOT NULL,           -- position within the filing
    PRIMARY KEY (accession, section_id)
);

-- One row per XBRL fact tagged in a 10-K/10-Q (inline XBRL), company-wide or per dimension.
-- Values are in base units (scale already applied: USD, not millions) and signed as displayed.
-- fiscal_year/fiscal_period describe the filing that reported the fact (dei focus), not the fact's own period;
-- period_start/period_end give the fact's period (period_start is NULL for point-in-time balances).
CREATE TABLE IF NOT EXISTS facts (
    accession     VARCHAR NOT NULL,         -- filings.accession
    ticker        VARCHAR NOT NULL,
    concept       VARCHAR NOT NULL,         -- 'us-gaap:Revenues'
    value         DOUBLE  NOT NULL,
    unit          VARCHAR,                  -- USD | shares | USD/shares | pure
    period_start  DATE,
    period_end    DATE    NOT NULL,
    fiscal_year   INTEGER,
    fiscal_period VARCHAR,                  -- Q1 | Q2 | Q3 | FY
    dimension     VARCHAR NOT NULL DEFAULT '',  -- '' = company-wide, else 'Axis=Member;Axis=Member'
    filed_date    DATE
);
CREATE INDEX IF NOT EXISTS idx_facts_lookup ON facts (ticker, concept, period_end);

-- Hand-curated list of XBRL concepts behind each metric the agent can ask for.
-- Several concepts may feed one metric_key; the lowest priority number wins per filer and period.
-- sign: multiplier to express the reported value in the metric's natural direction (-1 for cash outflows that
-- filers report as positive payments, e.g. capex), so free_cash_flow = operating_cash_flow + capex.
CREATE TABLE IF NOT EXISTS concept_map (
    concept    VARCHAR PRIMARY KEY,
    metric_key VARCHAR  NOT NULL,
    statement  VARCHAR  NOT NULL,           -- income | balance | cashflow
    sign       SMALLINT NOT NULL DEFAULT 1,
    unit       VARCHAR,
    priority   SMALLINT NOT NULL DEFAULT 1
);

-- Values computed from facts by the calc step (margins, growth, ratios, Q4 = FY - 9M YTD).
CREATE TABLE IF NOT EXISTS derived_metrics (
    ticker            VARCHAR NOT NULL,
    metric_key        VARCHAR NOT NULL,
    fiscal_year       INTEGER NOT NULL,
    fiscal_period     VARCHAR NOT NULL,     -- Q1 | Q2 | Q3 | Q4 | FY
    value             DOUBLE  NOT NULL,
    formula           VARCHAR NOT NULL,
    source_accessions VARCHAR[],
    PRIMARY KEY (ticker, metric_key, fiscal_year, fiscal_period)
);

-- One row per item in an 8-K (Item 9.01 exhibit lists are not events; they only set has_press_release).
-- summary is the item's opening sentences (extractive); officer_* are best-effort, Item 5.02 only.
CREATE SEQUENCE IF NOT EXISTS seq_event_id;
CREATE TABLE IF NOT EXISTS events (
    event_id          INTEGER PRIMARY KEY DEFAULT nextval('seq_event_id'),
    accession         VARCHAR NOT NULL,     -- filings.accession
    item_code         VARCHAR NOT NULL,
    event_date        DATE,                 -- filings.report_date
    category          VARCHAR,
    summary           VARCHAR,
    officer_name      VARCHAR,
    officer_action    VARCHAR,              -- appointed | resigned | retired | terminated | compensation
    has_press_release BOOLEAN
);
CREATE INDEX IF NOT EXISTS idx_events_accession ON events (accession);
