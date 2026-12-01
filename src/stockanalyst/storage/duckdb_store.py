"""DuckDB manifest store. Ingestion is the single writer; readers should open read_only=True."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import duckdb

from stockanalyst.ingestion.edgar_client import FilingRef

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class ManifestStore:
    def __init__(self, db_path: Path, read_only: bool = False):
        db_path = Path(db_path)
        if not read_only:
            db_path.parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(db_path), read_only=read_only)
        if not read_only:
            self.con.execute(SCHEMA_PATH.read_text())

    def upsert_filing(
        self,
        ref: FilingRef,
        status: str,
        local_path: Path | None = None,
        size_bytes: int | None = None,
        error: str | None = None,
    ) -> None:
        self.con.execute(
            """
            INSERT OR REPLACE INTO filings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ref.accession, ref.ticker, ref.cik, ref.form,
                ref.filing_date or None, ref.report_date or None, ref.items or None,
                ref.primary_document, ref.url,
                str(local_path) if local_path else None, size_bytes, status, error,
                datetime.now(timezone.utc).replace(tzinfo=None) if status == "downloaded" else None,
            ],
        )

    def latest(self, ticker: str, form: str):
        return self.con.execute(
            "SELECT * FROM filings WHERE ticker=? AND form=? ORDER BY filing_date DESC LIMIT 1",
            [ticker, form],
        ).fetchone()

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> "ManifestStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
