"""Manual batch: for each ticker, download the latest 8-K, 10-Q and 10-K and record them in DuckDB.

Run:  .venv/bin/python -m stockanalyst.ingestion.batch            # all 100 tickers
      .venv/bin/python -m stockanalyst.ingestion.batch AAPL MSFT  # specific tickers
Idempotent: files already on disk are not re-downloaded; manifest rows are upserted by accession.
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass, field

from stockanalyst.config import ROOT, Settings, load_settings
from stockanalyst.constants import FILING_FORMS, WATCHLIST_TICKERS
from stockanalyst.ingestion.edgar_client import EdgarClient, FilingFetcher
from stockanalyst.ingestion.exhibits import download_exhibits
from stockanalyst.storage.duckdb_store import ManifestStore

log = logging.getLogger("batch")


@dataclass
class BatchResult:
    downloaded: int = 0
    failed: list[str] = field(default_factory=list)   # "TICKER form: reason"
    missing: list[str] = field(default_factory=list)  # "TICKER form" with no filing found


def run_batch(tickers: tuple[str, ...] = WATCHLIST_TICKERS, settings: Settings | None = None) -> BatchResult:
    settings = settings or load_settings()
    db_path = ROOT / settings.raw.get("paths", {}).get("duckdb", "data/duckdb/stockanalyst.duckdb")
    result = BatchResult()

    with EdgarClient(settings.sec.user_agent, settings.sec.max_requests_per_second) as client, \
            ManifestStore(db_path) as store:
        fetcher = FilingFetcher(client, settings.raw_dir)
        for i, ticker in enumerate(tickers, 1):
            try:
                refs = fetcher.list_filings(ticker, forms=FILING_FORMS)  # newest first
            except Exception as exc:  # unknown ticker, network, etc. -> keep going
                log.error("[%d/%d] %s: listing failed: %s", i, len(tickers), ticker, exc)
                result.failed.append(f"{ticker} *: {exc}")
                continue

            latest = {}
            for ref in refs:
                latest.setdefault(ref.form, ref)

            for form in FILING_FORMS:
                ref = latest.get(form)
                if ref is None:
                    result.missing.append(f"{ticker} {form}")
                    continue
                try:
                    path = fetcher.download(ref)
                    store.upsert_filing(ref, "downloaded", path, path.stat().st_size)
                    if form == "8-K":
                        download_exhibits(fetcher.client, store, ref.accession, ref.cik, ref.primary_document, path)
                    result.downloaded += 1
                    log.info("[%d/%d] %s %s %s ok", i, len(tickers), ticker, form, ref.filing_date)
                except Exception as exc:
                    store.upsert_filing(ref, "failed", error=str(exc)[:500])
                    result.failed.append(f"{ticker} {form}: {exc}")
                    log.error("[%d/%d] %s %s failed: %s", i, len(tickers), ticker, form, exc)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("tickers", nargs="*", help="Tickers to ingest (default: the 100-ticker watchlist)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    tickers = tuple(t.upper() for t in args.tickers) or WATCHLIST_TICKERS
    res = run_batch(tickers)
    print(f"\nDownloaded: {res.downloaded} | Failed: {len(res.failed)} | Missing: {len(res.missing)}")
    for line in res.failed:
        print("  FAILED ", line)
    for line in res.missing:
        print("  MISSING", line)


if __name__ == "__main__":
    main()
