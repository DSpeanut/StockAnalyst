"""8-K exhibits: find Exhibit 99.1 (the press release) in the filing's own exhibit table, fetch it and parse it.

find_exhibit_links and exhibit_section are pure; download_exhibits does the HTTP and records each file in `exhibits`.
Run:  .venv/bin/python -m stockanalyst.ingestion.exhibits [TICKER ...]   # backfill every downloaded 8-K
Idempotent: files already on disk are not fetched again.
"""
from __future__ import annotations

import argparse
import logging
import re
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from stockanalyst.config import ROOT, load_settings
from stockanalyst.ingestion.edgar_client import ARCHIVE_URL, EdgarClient
from stockanalyst.ingestion.parser import Section, html_to_text
from stockanalyst.storage.duckdb_store import ManifestStore

log = logging.getLogger("exhibits")

EXHIBIT_NUMBERS = ("99.1",)
_EXHIBIT_CELL = re.compile(r"^(?:ex(?:hibit)?\.?\s*)?(\d{1,3}\.\d{1,2})$", re.I)


def find_exhibit_links(html: str, numbers: tuple[str, ...] = EXHIBIT_NUMBERS) -> dict[str, str]:
    """{exhibit number: href} from the 8-K's exhibit table (Item 9.01); falls back to a link named like ex99-1."""
    soup = BeautifulSoup(html, "lxml")
    found: dict[str, str] = {}
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        cells = [c for c in cells if c]
        link = tr.find("a", href=True)
        if link and cells and (m := _EXHIBIT_CELL.match(cells[0])) and m.group(1) in numbers:
            found.setdefault(m.group(1), link["href"])
    for number in numbers:
        if number in found:
            continue
        major, minor = number.split(".")
        named = re.compile(rf"ex(?:hibit)?[-_]?{major}[-_.]?0?{minor}", re.I)
        link = soup.find("a", href=named)
        if link:
            found[number] = link["href"]
    return found


def exhibit_section(number: str, html: str, order: int) -> Section:
    """Parse an exhibit into a Section (item_code 'EX-99.1') so the chunker treats it like an 8-K item."""
    text, tables = html_to_text(html)
    kind = "Press release" if number == "99.1" else "Exhibit"
    return Section("8-K", f"EX-{number}", kind, text, order, "", tuple(tables))


def download_exhibits(client: EdgarClient, store: ManifestStore, accession: str, cik: int, primary_document: str,
                      local_path: Path, numbers: tuple[str, ...] = EXHIBIT_NUMBERS) -> int:
    """Fetch the wanted exhibits of one 8-K next to its primary document. Returns how many are on disk."""
    html = Path(local_path).read_text(encoding="utf-8", errors="replace")
    base = ARCHIVE_URL.format(cik=cik, acc_nodash=accession.replace("-", ""), doc=primary_document)
    done = 0
    for number, href in find_exhibit_links(html, numbers).items():
        url = urljoin(base, urlsplit(href)._replace(fragment="").geturl())
        dest = Path(local_path).parent / PurePosixPath(urlsplit(url).path).name
        try:
            if not dest.exists():
                dest.write_bytes(client.get(url).content)
            store.upsert_exhibit(accession, number, dest.name, url, dest, dest.stat().st_size, "downloaded")
            done += 1
        except Exception as exc:  # one missing exhibit must not stop the batch
            store.upsert_exhibit(accession, number, dest.name, url, None, None, "failed", str(exc)[:500])
            log.error("%s exhibit %s failed: %s", accession, number, exc)
    return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("tickers", nargs="*", help="Tickers to backfill (default: every downloaded 8-K)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    settings = load_settings()
    db_path = ROOT / settings.raw.get("paths", {}).get("duckdb", "data/duckdb/stockanalyst.duckdb")
    tickers = tuple(t.upper() for t in args.tickers)
    fetched = without = failed = 0
    with EdgarClient(settings.sec.user_agent, settings.sec.max_requests_per_second) as client, \
            ManifestStore(db_path) as store:
        sql = ("SELECT accession, ticker, cik, primary_document, local_path FROM filings "
               "WHERE form='8-K' AND status='downloaded' AND local_path IS NOT NULL")
        params: list = []
        if tickers:
            sql += f" AND ticker IN ({', '.join('?' * len(tickers))})"
            params = list(tickers)
        rows = store.con.execute(sql + " ORDER BY ticker, filing_date", params).fetchall()
        for i, (accession, ticker, cik, document, path) in enumerate(rows, 1):
            got = download_exhibits(client, store, accession, cik, document, Path(path))
            fetched += got
            without += got == 0
            log.info("[%d/%d] %s 8-K %s: %s", i, len(rows), ticker, accession,
                     "Exhibit 99.1 saved" if got else "no Exhibit 99.1 link")
        failed = store.con.execute("SELECT count(*) FROM exhibits WHERE status='failed'").fetchone()[0]
    print(f"\n8-Ks: {len(rows)} | exhibits on disk: {fetched} | 8-Ks without a 99.1: {without} | failed in table: {failed}")


if __name__ == "__main__":
    main()
