"""Chunk every downloaded filing, embed the chunks and store them with their metadata in LanceDB.

Run:  .venv/bin/python -m stockanalyst.ingestion.index                  # every downloaded filing not yet indexed
      .venv/bin/python -m stockanalyst.ingestion.index AAPL MSFT        # specific tickers
      .venv/bin/python -m stockanalyst.ingestion.index --dry-run        # chunk and count tokens, no API calls
      .venv/bin/python -m stockanalyst.ingestion.index --limit 3        # first 3 pending filings (smoke test)
Idempotent: filings already in the index are skipped; --force re-embeds them. Parsing and chunking run in worker
processes; embedding and writing happen in this process, which is the index's single writer.
"""
from __future__ import annotations

import argparse
import logging
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from stockanalyst.config import ROOT, load_settings
from stockanalyst.ingestion.chunker import Chunk, FilingInfo, chunk_filing, count_tokens
from stockanalyst.ingestion.embedder import Embedder, OpenAIEmbedder
from stockanalyst.ingestion.exhibits import exhibit_section
from stockanalyst.ingestion.parser import parse_filing
from stockanalyst.storage.duckdb_store import ManifestStore
from stockanalyst.storage.lancedb_store import ChunkStore

log = logging.getLogger("index")


def _chunk_job(job: tuple) -> tuple[str, list[Chunk], str | None]:
    """Runs in a worker process: parse one filing (and its exhibits) and cut it into chunks."""
    accession, ticker, form, filed, period, path, exhibits = job
    try:
        sections = parse_filing(form, Path(path).read_text(encoding="utf-8", errors="replace"))
        for number, exhibit_path in exhibits:
            sections.append(exhibit_section(
                number, Path(exhibit_path).read_text(encoding="utf-8", errors="replace"), len(sections)))
        return accession, chunk_filing(FilingInfo(accession, ticker, form, filed, period), sections), None
    except Exception as exc:  # one bad filing must not stop the batch
        return accession, [], f"{type(exc).__name__}: {exc}"[:300]


def embed_and_store(store: ChunkStore, embedder: Embedder, accession: str, chunks: list[Chunk]) -> None:
    """Embed header + text of each chunk and replace the filing's rows in the index."""
    vectors = embedder.embed([c.embed_text for c in chunks]) if chunks else []
    store.replace_filing(accession, chunks, vectors)


@dataclass
class IndexResult:
    filings: int = 0
    skipped: int = 0
    chunks: int = 0
    est_tokens: int = 0       # our ~4-characters-per-token estimate, headers included
    tokens_used: int = 0      # what the embedding API reported
    failed: list[str] = field(default_factory=list)


def run_index(tickers: tuple[str, ...] | None = None, forms: tuple[str, ...] | None = None, force: bool = False,
              dry_run: bool = False, limit: int | None = None, workers: int | None = None,
              embedder: Embedder | None = None) -> IndexResult:
    settings = load_settings()
    cfg = settings.raw.get("embedding", {})
    model, dimension = cfg.get("model", "text-embedding-3-small"), int(cfg.get("dimension", 1536))
    db_path = ROOT / settings.raw.get("paths", {}).get("duckdb", "data/duckdb/stockanalyst.duckdb")
    index_path = ROOT / settings.raw.get("paths", {}).get("lancedb", "data/lancedb")

    store = None if dry_run else ChunkStore(index_path, model, dimension)
    embedder = None if dry_run else (embedder or OpenAIEmbedder(model, dimension, batch_size=int(cfg.get("batch_size", 128))))
    done = set() if (dry_run or force) else store.embedded_accessions()

    with ManifestStore(db_path, read_only=True) as manifest:
        filings = manifest.downloaded_filings(tickers, forms)
        jobs = [(acc, ticker, form, filed, period, path, manifest.exhibit_paths(acc) if form == "8-K" else [])
                for acc, ticker, form, filed, period, path in filings if acc not in done]
    result = IndexResult(skipped=len(filings) - len(jobs))
    jobs = jobs[:limit] if limit else jobs
    meta = {job[0]: f"{job[1]} {job[2]} {job[0]}" for job in jobs}

    with ProcessPoolExecutor(max_workers=workers or max(1, (os.cpu_count() or 2) - 1)) as pool:
        futures = [pool.submit(_chunk_job, job) for job in jobs]
        for n, fut in enumerate(as_completed(futures), 1):
            accession, chunks, error = fut.result()
            tag = meta[accession]
            if error:
                result.failed.append(f"{tag}: {error}")
                log.error("[%d/%d] %s chunking failed: %s", n, len(jobs), tag, error)
                continue
            tokens = sum(c.token_count + count_tokens(c.header) for c in chunks)
            if not dry_run:
                try:
                    embed_and_store(store, embedder, accession, chunks)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code in (400, 401, 403):  # bad key, quota or request: retrying cannot help
                        raise
                    result.failed.append(f"{tag}: {exc}"[:300])
                    log.error("[%d/%d] %s not embedded: %s", n, len(jobs), tag, exc)
                    continue
                except Exception as exc:
                    result.failed.append(f"{tag}: {type(exc).__name__}: {exc}"[:300])
                    log.error("[%d/%d] %s not stored: %s", n, len(jobs), tag, exc)
                    continue
            result.filings += 1
            result.chunks += len(chunks)
            result.est_tokens += tokens
            log.info("[%d/%d] %s: %d chunks, ~%dk tokens", n, len(jobs), tag, len(chunks), tokens // 1000)

    if not dry_run:
        result.tokens_used = embedder.tokens_used if hasattr(embedder, "tokens_used") else 0
        if result.filings:
            store.create_indexes()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("tickers", nargs="*", help="Tickers to index (default: every downloaded filing)")
    parser.add_argument("--forms", nargs="+", choices=["8-K", "10-Q", "10-K"], default=None)
    parser.add_argument("--force", action="store_true", help="Re-embed filings that are already indexed")
    parser.add_argument("--dry-run", action="store_true", help="Chunk and count tokens; no API calls, nothing written")
    parser.add_argument("--limit", type=int, default=None, help="Only the first N pending filings")
    parser.add_argument("--workers", type=int, default=None, help="Chunking processes (default: CPUs - 1)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per API request is noise
    res = run_index(tuple(t.upper() for t in args.tickers) or None, tuple(args.forms) if args.forms else None,
                    args.force, args.dry_run, args.limit, args.workers)
    print(f"\nFilings: {res.filings} indexed, {res.skipped} already indexed, {len(res.failed)} failed | "
          f"chunks: {res.chunks:,} | estimated tokens: {res.est_tokens:,}"
          + ("" if args.dry_run else f" | tokens billed by the API: {res.tokens_used:,}"))
    for line in res.failed:
        print("  FAILED", line)


if __name__ == "__main__":
    main()
