"""Project-wide constants: the default top-50 watchlist, grouped by sector.

Tickers use SEC's spelling (e.g. BRK-B, not BRK.B). Edit freely; on-demand tickers can be added at runtime.
"""
from __future__ import annotations

WATCHLIST_BY_SECTOR: dict[str, tuple[str, ...]] = {
    "S&P 500 top 10": ("AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "BRK-B", "AVGO", "JPM"),
    "Technology": ("ORCL", "AMD", "CRM", "ADBE", "CSCO", "QCOM"),
    "Healthcare": ("LLY", "UNH", "JNJ", "ABBV", "MRK", "TMO"),
    "Financials": ("V", "MA", "BAC", "GS", "MS"),
    "Consumer Discretionary": ("HD", "MCD", "NKE"),
    "Consumer Staples": ("WMT", "PG", "KO", "COST", "PEP"),
    "Energy": ("XOM", "CVX", "COP"),
    "Industrials": ("CAT", "GE", "RTX", "HON"),
    "Communication Services": ("NFLX", "DIS", "TMUS"),
    "Utilities": ("NEE", "DUK"),
    "Real Estate": ("PLD", "AMT"),
    "Materials": ("LIN",),
}

TOP_50_TICKERS: tuple[str, ...] = tuple(t for group in WATCHLIST_BY_SECTOR.values() for t in group)

SECTOR_BY_TICKER: dict[str, str] = {
    t: sector for sector, group in WATCHLIST_BY_SECTOR.items() for t in group
}

# Filing forms we ingest.
FILING_FORMS: tuple[str, ...] = ("8-K", "10-Q", "10-K")

assert len(TOP_50_TICKERS) == 50 and len(set(TOP_50_TICKERS)) == 50, "watchlist must be 50 unique tickers"
