"""Derived metrics computed from the facts table: Q4 flows (FY - 9M YTD), margins, free cash flow, growth, ratios.

Company-wide facts are mapped to metric_key through concept_map, then labelled with a fiscal period from their own
dates relative to the filing that reported them (a 10-Q also carries the prior-year comparatives, so a single
filing yields year-over-year pairs). Cash-flow statements are year-to-date, so only Q1, Q4 and FY cash flows
exist; Q2 and Q3 would need YTD differences and are not derived.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import duckdb

# flows that add up across quarters; per-share and share-count metrics do not
ADDITIVE = {
    "revenue", "cost_of_revenue", "gross_profit", "research_and_development", "sga", "operating_expenses",
    "operating_income", "pretax_income", "income_tax", "net_income", "operating_cash_flow", "capex",
    "share_repurchases", "dividends_paid", "depreciation_amortization", "stock_based_comp",
}
GROWTH_OF = ("revenue", "operating_income", "net_income", "eps_diluted")
PERIODS = ("Q1", "Q2", "Q3", "Q4", "FY")

_QUERY = """
SELECT f.ticker, m.metric_key, m.priority, m.sign, f.value, f.period_start, f.period_end,
       f.accession, f.filed_date, f.fiscal_year, f.fiscal_period, fl.report_date, fl.form
FROM facts f
JOIN concept_map m ON m.concept = f.concept AND (m.unit IS NULL OR m.unit = f.unit)
JOIN filings fl ON fl.accession = f.accession
WHERE f.dimension = '' AND f.fiscal_year IS NOT NULL AND f.fiscal_period IS NOT NULL AND fl.report_date IS NOT NULL
"""


@dataclass(frozen=True)
class _Value:
    value: float
    start: date | None
    accessions: tuple[str, ...]


def _years_back(report_date: date, end: date) -> int | None:
    """Whole fiscal years between a fact's period end and the filing's period end (52/53-week tolerant)."""
    days = (report_date - end).days
    k = round(days / 365.25)
    return k if 0 <= k <= 4 and abs(days - k * 365.25) <= 20 else None


def _label(form: str, fy: int, fp: str, report_date: date, start: date | None, end: date,
           prior_year_end: date | None) -> tuple[int, str] | None:
    """(fiscal_year, tag) for a fact; tag is Q1-Q3 or FY, or YTD6 / YTD9 (used only to derive Q4)."""
    k = _years_back(report_date, end)
    if start is None:  # point-in-time balance
        if k is not None:
            return fy - k, fp
        if prior_year_end is not None and abs((end - prior_year_end).days) <= 3:
            return fy - 1, "FY"  # the prior fiscal year-end shown beside a 10-Q's balance sheet
        return None
    if k is None:
        return None
    months = (end - start).days / 30.4
    if form == "10-K":
        return (fy - k, "FY") if 11 <= months <= 12.6 else None
    if 2.5 <= months <= 3.5:
        return fy - k, fp
    if 5.5 <= months <= 6.5:
        return fy - k, "YTD6"
    if 8.5 <= months <= 9.5:
        return fy - k, "YTD9"
    return None


def compute_derived(con: duckdb.DuckDBPyConnection) -> list[tuple]:
    rows = con.execute(_QUERY).fetchall()

    # the day before a filing's earliest current-period duration is its prior fiscal year-end
    prior_year_end: dict[str, date] = {}
    for *_, start, end, accession, _filed, _fy, _fp, report_date, _form in rows:
        if start is not None and end == report_date:
            prior_year_end[accession] = min(prior_year_end.get(accession, start), start)
    prior_year_end = {a: s - timedelta(days=1) for a, s in prior_year_end.items()}

    best: dict[tuple, tuple[tuple, _Value]] = {}
    for ticker, metric, priority, sign, value, start, end, accession, filed, fy, fp, report_date, form in rows:
        label = _label(form, fy, fp, report_date, start, end, prior_year_end.get(accession))
        if label is None:
            continue
        key, rank = (ticker, metric, *label), (priority, -filed.toordinal() if filed else 0)
        if key not in best or rank < best[key][0]:
            best[key] = (rank, _Value(value * sign, start, (accession,)))
    vals = {k: v for k, (_, v) in best.items()}

    out: dict[tuple, tuple[float, str, set[str]]] = {}

    def put(ticker, metric, fy, fp, value, formula, *inputs):
        if math.isfinite(value):
            out[(ticker, metric, fy, fp)] = (value, formula, {a for v in inputs for a in v.accessions})

    for (ticker, metric, fy, tag), fy_val in list(vals.items()):  # Q4 = FY - 9M YTD
        ytd = vals.get((ticker, metric, fy, "YTD9"))
        if tag == "FY" and metric in ADDITIVE and ytd and fy_val.start and ytd.start \
                and abs((fy_val.start - ytd.start).days) <= 10:
            vals[(ticker, metric, fy, "Q4")] = _Value(fy_val.value - ytd.value, ytd.start, fy_val.accessions + ytd.accessions)
            put(ticker, metric, fy, "Q4", fy_val.value - ytd.value, "FY - 9M YTD", fy_val, ytd)

    for ticker, fy, fp in sorted({(t, fy, fp) for t, _, fy, fp in vals if fp in PERIODS}):
        get = lambda metric, year=fy: vals.get((ticker, metric, year, fp))
        rev = get("revenue")
        if rev and rev.value > 0:
            gp, cost = get("gross_profit"), get("cost_of_revenue")
            if gp:
                put(ticker, "gross_margin", fy, fp, gp.value / rev.value, "gross_profit / revenue", gp, rev)
            elif cost:
                put(ticker, "gross_margin", fy, fp, (rev.value - cost.value) / rev.value,
                    "(revenue - cost_of_revenue) / revenue", rev, cost)
            for numerator, name in (("operating_income", "operating_margin"), ("net_income", "net_margin")):
                if n := get(numerator):
                    put(ticker, name, fy, fp, n.value / rev.value, f"{numerator} / revenue", n, rev)
        if (ocf := get("operating_cash_flow")) and (capex := get("capex")):
            put(ticker, "free_cash_flow", fy, fp, ocf.value + capex.value, "operating_cash_flow + capex", ocf, capex)
        for metric in GROWTH_OF:
            cur, prior = get(metric), get(metric, fy - 1)
            if cur and prior and prior.value > 0:
                put(ticker, f"{metric}_growth_yoy", fy, fp, cur.value / prior.value - 1,
                    f"{metric} / prior-year {metric} - 1", cur, prior)
        tca, tcl = get("total_current_assets"), get("total_current_liabilities")
        if tca and tcl and tcl.value > 0:
            put(ticker, "current_ratio", fy, fp, tca.value / tcl.value,
                "total_current_assets / total_current_liabilities", tca, tcl)
        equity, ltd = get("shareholders_equity"), get("long_term_debt")
        if equity and equity.value > 0 and ltd:
            cd = get("current_debt")
            put(ticker, "debt_to_equity", fy, fp, (ltd.value + (cd.value if cd else 0)) / equity.value,
                "(long_term_debt + current_debt) / shareholders_equity", ltd, equity, *([cd] if cd else []))
        if fp == "FY" and equity and equity.value > 0 and (ni := get("net_income")):
            put(ticker, "roe", fy, fp, ni.value / equity.value, "net_income / shareholders_equity (year-end)", ni, equity)

    return [(t, m, fy, fp, v, formula, sorted(acc)) for (t, m, fy, fp), (v, formula, acc) in sorted(out.items())]
