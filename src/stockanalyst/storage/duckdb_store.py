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

    def _insert(self, table: str, columns: tuple[str, ...], rows: list[tuple], chunk: int = 200) -> None:
        marks = "(" + ", ".join("?" * len(columns)) + ")"
        for i in range(0, len(rows), chunk):
            batch = rows[i:i + chunk]
            self.con.execute(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES " + ", ".join([marks] * len(batch)),
                [v for row in batch for v in row],
            )

    def downloaded_filings(self, tickers: tuple[str, ...] | None = None,
                           forms: tuple[str, ...] | None = None) -> list[tuple]:
        """(accession, ticker, form, filing_date, report_date, local_path) of every downloaded filing."""
        sql = ("SELECT accession, ticker, form, filing_date, report_date, local_path FROM filings "
               "WHERE status='downloaded' AND local_path IS NOT NULL")
        params: list = []
        for column, values in (("ticker", tickers), ("form", forms)):
            if values:
                sql += f" AND {column} IN ({', '.join('?' * len(values))})"
                params += list(values)
        return self.con.execute(sql + " ORDER BY ticker, form, filing_date", params).fetchall()

    def replace_parsed(self, accession: str, sections: list[tuple], facts: list[tuple], events: list[tuple]) -> None:
        """Swap in everything parsed from one filing, atomically. Rows: see the columns below / schema.sql."""
        self.con.execute("BEGIN")
        try:
            for table in ("sections", "facts", "events"):
                self.con.execute(f"DELETE FROM {table} WHERE accession = ?", [accession])
            self._insert("sections", ("accession", "section_id", "part", "item_code", "title", "char_count",
                                      "table_count", "ord"), sections)
            self._insert("facts", ("accession", "ticker", "concept", "value", "unit", "period_start",
                                   "period_end", "fiscal_year", "fiscal_period", "dimension", "filed_date"), facts)
            self._insert("events", ("accession", "item_code", "event_date", "category", "summary",
                                    "officer_name", "officer_action", "has_press_release"), events)
            self.con.execute("COMMIT")
        except Exception:
            self.con.execute("ROLLBACK")
            raise

    def upsert_exhibit(self, accession: str, exhibit_no: str, document: str | None, url: str | None,
                       local_path: Path | None, size_bytes: int | None, status: str, error: str | None = None) -> None:
        self.con.execute("INSERT OR REPLACE INTO exhibits VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         [accession, exhibit_no, document, url, str(local_path) if local_path else None,
                          size_bytes, status, error])

    def exhibit_paths(self, accession: str) -> list[tuple[str, str]]:
        """(exhibit_no, local_path) of the exhibits downloaded for a filing."""
        return self.con.execute("SELECT exhibit_no, local_path FROM exhibits WHERE accession=? AND status='downloaded' "
                                "ORDER BY exhibit_no", [accession]).fetchall()

    def load_concept_map(self, rows: list[tuple]) -> None:
        self.con.execute("DELETE FROM concept_map")
        self._insert("concept_map", ("concept", "metric_key", "statement", "sign", "unit", "priority"), rows)

    def replace_derived(self, rows: list[tuple]) -> None:
        self.con.execute("DELETE FROM derived_metrics")
        self._insert("derived_metrics", ("ticker", "metric_key", "fiscal_year", "fiscal_period", "value",
                                         "formula", "source_accessions"), rows)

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
