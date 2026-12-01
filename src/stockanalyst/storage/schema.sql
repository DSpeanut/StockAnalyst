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
