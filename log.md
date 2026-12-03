# StockAnalyst working log

Major changes and important steps, newest first. Add an entry whenever a module lands, the schema changes, a data run
finishes, a decision is made or something blocks. Keep entries short: what changed, why, the result, what is open.
Commit hashes are on `feature/data_ingestion`.

## Open items

- **Embedding run not done.** The vector index is empty. `OPENAI_API_KEY` in `~/.zshrc` is rejected (401). The key in
  `../stockgenie/.env` works (tested 2026-12-03), so run the index with that key exported for the command.
- **Retrieval** (hybrid search, routing between SQL and vector search) is undecided; the user will think about it.
- **History backfill** depth is undecided (proposal: 3 years of 10-K/10-Q, 12 months of 8-K). Today: latest filing per form.
- **Section gaps:** no sections parsed for GE 10-K/10-Q, HON 10-K, MCD 10-K, MS 10-K/10-Q, C 10-K/10-Q and the SBUX
  earnings 8-K (bank-style or inline Item headings). Their XBRL facts loaded normally.
- **Data gaps:** WFC 10-K has no facts (financials are probably in an exhibit); XOM has no 10-K.
- No LLM is wired into `agent/` yet (stubs only). `../stockgenie` holds OpenAI config (`OPENAI_MODEL=gpt-4o`).

<!-- new entries go below this line -->

## 2026-12-03: Chunker, exhibits and vector index built; embedding blocked on the API key

- **Exhibit 99.1 (press release) fetched for 8-Ks** (`ingestion/exhibits.py`, new `exhibits` table, hooked into
  `batch.py`). The 8-K body is boilerplate; the earnings text and quotes live in the exhibit. 54 of 100 8-Ks have one;
  the rest are non-earnings filings without a press release.
- **Chunkers** (`ingestion/chunker.py`), separate for each form family:
  - 8-K: one chunk per item or exhibit, no overlap, at most 1,500 tokens; Item 9.01 skipped.
  - 10-K / 10-Q: one stream per filing, 700-token chunks with 15% overlap, chunks may span item boundaries
    (header names the item where a chunk starts). Tables stay whole as their own chunks. Statement tables (10-K
    Item 8, 10-Q Part I Item 1) are left out because XBRL `facts` already holds those numbers.
  - Every chunk gets a one-line header (`AAPL | 10-Q | period ... | filed ... | Part II, Item 1A ...`).
  - Token counts are an estimate (~4 characters per token) until an embedding model fixes the tokenizer.
  - Over all 299 filings: 31,826 chunks, about 15.9M tokens with headers (8-K 1,046, 10-Q 9,088, 10-K 21,692).
- **Embedding + vector store:** `ingestion/embedder.py` (OpenAI REST via httpx), `storage/lancedb_store.py` (`chunks`
  table: vector plus typed metadata, FTS index, refuses a different model or dimension), `ingestion/index.py`
  (`--dry-run`, `--limit`, `--force`, skips indexed filings). Model: `text-embedding-3-small`, 1536 dimensions.
- **Environment limits found:** this Intel Mac on Python 3.14 has no wheels for `torch` or `onnxruntime`, so no local
  embedding models; LanceDB only installs at 0.25.x (pinned `>=0.25,<0.26`). The cached MiniLM would also truncate our
  chunks (256-token limit).
- **Blocked:** the shell's `OPENAI_API_KEY` returns 401; the `stockgenie` project's key works. Nothing embedded yet.
- 44 tests pass.

## 2026-12-03: Watchlist expanded from 50 to 100 tickers (6c2d6ce)

- Regrouped by GICS sector and added 50 US domestic filers to fill thin sectors (Materials 1 to 5, Utilities 2 to 5,
  Real Estate 2 to 5, Energy 3 to 7, Industrials 4 to 12). `TOP_50_TICKERS` is now `WATCHLIST_TICKERS`.
- Downloaded and parsed the new filings: 299 filings, 3,130 sections, 424,341 facts, 4,482 derived metrics, 117 events.
  All 100 tickers have facts and derived metrics. Revenue is tagged for 97 of 100 tickers; most banks lack operating income (4 of 14 Financials have it).

## 2026-12-03: 8-K event extraction improved (7f85183)

- Summaries skip leading sub-headings; `event_date` comes from the item's own "On <date>" sentence.
- Officer action is read from the opening text and only verb forms of "terminated" count; name patterns run most
  specific first; honorifics dropped. All 14 Item 5.02 events checked by eye. `pipeline --forms 8-K` re-parses 8-Ks only.

## 2026-12-03: Fix: 8-K table of contents crashed the batch (cfb579f)

- Some 8-Ks list every item in a table of contents, so an item appeared twice and broke the
  `(accession, section_id)` key. `parse_8k` now keeps the last occurrence of each item ("longest body" was tried and
  picked the TOC leftovers for short items). The pipeline also logs a failing filing and continues.

## 2026-12-02: Parser, XBRL facts, 8-K events and derived metrics into DuckDB (0e5af81)

- New tables next to `filings`: `sections`, `facts`, `concept_map`, `derived_metrics`, `events`. Design agreed first as
  a diagram. Choices: child tables key on `filings.accession` without `REFERENCES` (DuckDB would reject
  `INSERT OR REPLACE` on `filings`); `concept_map` has an extra `priority` column; officer fields live on `events` as
  nullable columns; segment facts stay in `facts` with a `dimension` column; metrics a filer does not tag stay empty.
- `xbrl.py` reads inline XBRL (scale, sign, units, periods, dimensions). `derived.py` computes Q4 as FY minus 9M YTD,
  margins, free cash flow, YoY growth and ratios. Checked on Apple: Q4 FY2025 revenue 102,466M, FY2026 growth 15.06%.
- Parser table fix: tables with `colspan` are rebuilt from their grid so stacked headers line up with their numbers;
  `( 171 )` becomes `(171)`.
- First full run: 149 filings, 201,296 facts.
