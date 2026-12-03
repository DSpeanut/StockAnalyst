"""Parse downloaded filings into DuckDB: sections, XBRL facts (10-K/10-Q), events (8-K), then derived metrics.

Run:  .venv/bin/python -m stockanalyst.ingestion.pipeline            # every downloaded filing in the manifest
      .venv/bin/python -m stockanalyst.ingestion.pipeline AAPL MSFT  # specific tickers
      .venv/bin/python -m stockanalyst.ingestion.pipeline --forms 8-K # only the 8-Ks (events)
Idempotent: a filing's child rows are replaced as a unit; concept_map and derived_metrics are rebuilt each run.
"""
from __future__ import annotations

import argparse
import logging
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from stockanalyst.config import ROOT, load_settings
from stockanalyst.ingestion.concept_map import CONCEPT_MAP
from stockanalyst.ingestion.derived import compute_derived
from stockanalyst.ingestion.events import extract_events
from stockanalyst.ingestion.parser import parse_filing
from stockanalyst.ingestion.xbrl import extract_facts
from stockanalyst.storage.duckdb_store import ManifestStore

log = logging.getLogger("pipeline")


def _parse_one(job: tuple) -> dict:
    """Runs in a worker process: parse one filing into plain rows (no DB access)."""
    accession, ticker, form, filed, report_date, path = job
    res = {"accession": accession, "ticker": ticker, "form": form, "sections": [], "facts": [], "events": [],
           "skipped": 0, "error": None}
    try:
        sections = parse_filing(form, Path(path).read_text(encoding="utf-8", errors="replace"))
        res["sections"] = [(accession, s.section_id, s.part or None, s.item_code, s.title, len(s.text),
                            len(s.tables), s.order) for s in sections]
        if form in ("10-K", "10-Q"):
            doc = extract_facts(Path(path).read_bytes())
            res["skipped"] = doc.skipped
            res["facts"] = [(accession, ticker, f.concept, f.value, f.unit, f.period_start, f.period_end,
                             doc.fiscal_year, doc.fiscal_period, f.dimension, filed) for f in doc.facts]
        else:
            # an item's own date wins over the filing's report date, unless it is later than the filing itself
            res["events"] = [(accession, e.item_code,
                              e.event_date if e.event_date and (filed is None or e.event_date <= filed) else report_date,
                              e.category, e.summary, e.officer_name, e.officer_action, e.has_press_release)
                             for e in extract_events(sections)]
    except Exception as exc:  # one bad filing must not stop the batch
        res["error"] = f"{type(exc).__name__}: {exc}"[:300]
    return res


@dataclass
class PipelineResult:
    filings: int = 0
    sections: int = 0
    facts: int = 0
    events: int = 0
    derived: int = 0
    no_sections: list[str] = field(default_factory=list)   # "TICKER form accession"
    no_facts: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def run_pipeline(tickers: tuple[str, ...] | None = None, workers: int | None = None,
                 forms: tuple[str, ...] | None = None) -> PipelineResult:
    settings = load_settings()
    db_path = ROOT / settings.raw.get("paths", {}).get("duckdb", "data/duckdb/stockanalyst.duckdb")
    result = PipelineResult()
    with ManifestStore(db_path) as store:
        jobs = store.downloaded_filings(tickers, forms)
        with ProcessPoolExecutor(max_workers=workers or max(1, (os.cpu_count() or 2) - 1)) as pool:
            futures = {pool.submit(_parse_one, job): job for job in jobs}
            for done, fut in enumerate(as_completed(futures), 1):
                res = fut.result()
                tag = f"{res['ticker']} {res['form']} {res['accession']}"
                if res["error"]:
                    result.failed.append(f"{tag}: {res['error']}")
                    log.error("[%d/%d] %s failed: %s", done, len(jobs), tag, res["error"])
                    continue
                try:
                    store.replace_parsed(res["accession"], res["sections"], res["facts"], res["events"])
                except duckdb.Error as exc:  # rolled back; keep going with the other filings
                    result.failed.append(f"{tag}: {exc}"[:300])
                    log.error("[%d/%d] %s not saved: %s", done, len(jobs), tag, exc)
                    continue
                result.filings += 1
                result.sections += len(res["sections"])
                result.facts += len(res["facts"])
                result.events += len(res["events"])
                if not res["sections"]:
                    result.no_sections.append(tag)
                if res["form"] != "8-K" and not res["facts"]:
                    result.no_facts.append(tag)
                log.info("[%d/%d] %s: %d sections, %d facts, %d events", done, len(jobs), tag,
                         len(res["sections"]), len(res["facts"]), len(res["events"]))
        store.load_concept_map(CONCEPT_MAP)
        derived = compute_derived(store.con)
        store.replace_derived(derived)
        result.derived = len(derived)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("tickers", nargs="*", help="Tickers to parse (default: every downloaded filing)")
    parser.add_argument("--workers", type=int, default=None, help="Parser processes (default: CPUs - 1)")
    parser.add_argument("--forms", nargs="+", choices=["8-K", "10-Q", "10-K"], default=None,
                        help="Only re-parse these forms (default: all)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    res = run_pipeline(tuple(t.upper() for t in args.tickers) or None, args.workers,
                       tuple(args.forms) if args.forms else None)
    print(f"\nFilings: {res.filings} | sections: {res.sections} | facts: {res.facts} | events: {res.events} "
          f"| derived metrics: {res.derived}")
    for label, items in (("NO SECTIONS", res.no_sections), ("NO FACTS", res.no_facts), ("FAILED", res.failed)):
        for line in items:
            print(f"  {label:<11} {line}")


if __name__ == "__main__":
    main()
