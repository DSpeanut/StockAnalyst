"""Project-wide constants: the default 100-ticker watchlist, grouped by GICS sector.

Tickers use SEC's spelling (e.g. BRK-B, not BRK.B). Only US domestic filers (10-K / 10-Q / 8-K), no 20-F filers.
Edit freely; on-demand tickers can be added at runtime.
"""
from __future__ import annotations

WATCHLIST_BY_SECTOR: dict[str, tuple[str, ...]] = {
    "Information Technology": ("AAPL", "MSFT", "NVDA", "AVGO", "ORCL", "AMD", "CRM", "ADBE", "CSCO", "QCOM",
                               "IBM", "INTU", "TXN", "AMAT"),
    "Communication Services": ("GOOGL", "META", "NFLX", "DIS", "TMUS", "CMCSA", "VZ"),
    "Consumer Discretionary": ("AMZN", "TSLA", "HD", "MCD", "NKE", "LOW", "SBUX", "BKNG", "TJX", "GM"),
    "Financials": ("BRK-B", "JPM", "V", "MA", "BAC", "GS", "MS", "WFC", "C", "BLK", "SCHW", "AXP", "SPGI", "CB"),
    "Health Care": ("LLY", "UNH", "JNJ", "ABBV", "MRK", "TMO", "PFE", "ABT", "DHR", "AMGN", "ISRG", "MDT", "CVS"),
    "Consumer Staples": ("WMT", "PG", "KO", "COST", "PEP", "MDLZ", "MO", "CL"),
    "Energy": ("XOM", "CVX", "COP", "SLB", "EOG", "MPC", "WMB"),
    "Industrials": ("CAT", "GE", "RTX", "HON", "UNP", "UPS", "BA", "LMT", "DE", "ETN", "MMM", "WM"),
    "Utilities": ("NEE", "DUK", "SO", "AEP", "D"),
    "Real Estate": ("PLD", "AMT", "EQIX", "PSA", "O"),
    "Materials": ("LIN", "SHW", "APD", "FCX", "NEM"),
}

WATCHLIST_TICKERS: tuple[str, ...] = tuple(t for group in WATCHLIST_BY_SECTOR.values() for t in group)

SECTOR_BY_TICKER: dict[str, str] = {
    t: sector for sector, group in WATCHLIST_BY_SECTOR.items() for t in group
}

# Filing forms we ingest.
FILING_FORMS: tuple[str, ...] = ("8-K", "10-Q", "10-K")

assert len(WATCHLIST_TICKERS) == 100 and len(set(WATCHLIST_TICKERS)) == 100, "watchlist must be 100 unique tickers"
