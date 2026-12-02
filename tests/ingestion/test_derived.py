from datetime import date

import pytest

from stockanalyst.ingestion.concept_map import CONCEPT_MAP
from stockanalyst.ingestion.derived import compute_derived
from stockanalyst.storage.duckdb_store import ManifestStore

COLS = ("accession", "ticker", "concept", "value", "unit", "period_start", "period_end", "fiscal_year",
        "fiscal_period", "dimension", "filed_date")
D = date


@pytest.fixture
def store():
    with ManifestStore(":memory:") as s:
        s.load_concept_map(CONCEPT_MAP)
        for acc, form, report, filed in (("K", "10-K", D(2026, 9, 26), D(2026, 11, 3)),
                                         ("Q", "10-Q", D(2026, 6, 27), D(2026, 7, 31))):
            s.con.execute("INSERT INTO filings (accession, ticker, cik, form, report_date, filing_date, status) "
                          "VALUES (?, 'X', 1, ?, ?, ?, 'downloaded')", [acc, form, report, filed])
        yield s


def fact(acc, concept, value, start, end, fy, fp, unit="USD"):
    return (acc, "X", f"us-gaap:{concept}", value, unit, start, end, fy, fp, "", D(2026, 1, 1))


def load(store, rows):
    store._insert("facts", COLS, rows)
    return {(m, fy, fp): (v, formula) for _, m, fy, fp, v, formula, _ in compute_derived(store.con)}


def test_q4_is_full_year_minus_nine_months_and_feeds_margins_and_growth(store):
    rev, ni = "RevenueFromContractWithCustomerExcludingAssessedTax", "NetIncomeLoss"
    got = load(store, [
        # 10-K FY2026: FY2026 and FY2025 (52/53-week ends differ by a day)
        fact("K", rev, 500, D(2025, 9, 28), D(2026, 9, 26), 2026, "FY"),
        fact("K", rev, 420, D(2024, 9, 29), D(2025, 9, 27), 2026, "FY"),
        fact("K", ni, 125, D(2025, 9, 28), D(2026, 9, 26), 2026, "FY"),
        # 10-Q Q3 FY2026: three-month and nine-month, current and prior year
        fact("Q", rev, 109, D(2026, 3, 29), D(2026, 6, 27), 2026, "Q3"),
        fact("Q", rev, 94, D(2025, 3, 30), D(2025, 6, 28), 2026, "Q3"),
        fact("Q", rev, 364, D(2025, 9, 28), D(2026, 6, 27), 2026, "Q3"),
        fact("Q", rev, 313, D(2024, 9, 29), D(2025, 6, 28), 2026, "Q3"),
        fact("Q", ni, 89, D(2025, 9, 28), D(2026, 6, 27), 2026, "Q3"),
    ])
    assert got[("revenue", 2026, "Q4")] == (136, "FY - 9M YTD")
    assert got[("revenue", 2025, "Q4")][0] == 107
    assert got[("net_income", 2026, "Q4")][0] == 36
    assert got[("net_margin", 2026, "FY")][0] == pytest.approx(0.25)
    assert got[("net_margin", 2026, "Q4")][0] == pytest.approx(36 / 136)
    assert got[("revenue_growth_yoy", 2026, "FY")][0] == pytest.approx(500 / 420 - 1)
    assert got[("revenue_growth_yoy", 2026, "Q4")][0] == pytest.approx(136 / 107 - 1)
    assert ("revenue", 2026, "Q3") not in got  # reported quarters are facts, not derived


def test_balance_ratios_use_prior_year_end_beside_a_10q_balance_sheet(store):
    got = load(store, [
        fact("Q", "Revenues", 364, D(2025, 9, 28), D(2026, 6, 27), 2026, "Q3"),  # nine months start the day after year-end
        fact("Q", "AssetsCurrent", 180, None, D(2026, 6, 27), 2026, "Q3"),
        fact("Q", "LiabilitiesCurrent", 120, None, D(2026, 6, 27), 2026, "Q3"),
        fact("Q", "AssetsCurrent", 150, None, D(2025, 9, 27), 2026, "Q3"),     # prior fiscal year-end
        fact("Q", "LiabilitiesCurrent", 150, None, D(2025, 9, 27), 2026, "Q3"),
        fact("Q", "StockholdersEquity", 90, None, D(2026, 3, 28), 2026, "Q3"),  # a mid-year equity balance: ignored
    ])
    assert got[("current_ratio", 2026, "Q3")][0] == pytest.approx(1.5)
    assert got[("current_ratio", 2025, "FY")][0] == pytest.approx(1.0)
    assert not any(m == "debt_to_equity" for m, *_ in got)


def test_capex_sign_makes_free_cash_flow_a_sum(store):
    got = load(store, [
        fact("K", "NetCashProvidedByUsedInOperatingActivities", 200, D(2025, 9, 28), D(2026, 9, 26), 2026, "FY"),
        fact("K", "PaymentsToAcquirePropertyPlantAndEquipment", 30, D(2025, 9, 28), D(2026, 9, 26), 2026, "FY"),
    ])
    assert got[("free_cash_flow", 2026, "FY")] == (170, "operating_cash_flow + capex")
