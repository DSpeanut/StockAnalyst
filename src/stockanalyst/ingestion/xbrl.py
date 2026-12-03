"""Extract XBRL facts from an inline-XBRL filing (10-K / 10-Q): bytes -> XbrlDocument. Pure function (no I/O).

Every figure in the statements is an <ix:nonFraction> tag naming a concept, a context (period + dimensions) and a
unit. Values come back in base units: the tag's `scale` is applied (78,678 at scale 6 -> 78_678_000_000) and
`sign="-"` negates. Facts that repeat in the notes with the same concept/unit/period/dimension are kept once.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from lxml import etree

_XSI_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
_DEI_FOCUS = {"dei:DocumentFiscalYearFocus", "dei:DocumentFiscalPeriodFocus"}


@dataclass(frozen=True)
class Fact:
    concept: str            # "us-gaap:Revenues"
    value: float
    unit: str               # USD | shares | USD/shares | pure
    period_start: date | None   # None for point-in-time (instant) facts
    period_end: date
    dimension: str          # "" = company-wide, else "Axis=Member;Axis=Member"


@dataclass(frozen=True)
class XbrlDocument:
    facts: tuple[Fact, ...]
    fiscal_year: int | None     # dei:DocumentFiscalYearFocus
    fiscal_period: str | None   # dei:DocumentFiscalPeriodFocus: Q1 | Q2 | Q3 | FY
    skipped: int = 0            # numeric tags we could not read (unknown format, missing context)


def _local(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _text(el) -> str:
    return "".join(el.itertext()).strip()


def _number(text: str, fmt: str | None) -> float:
    kind = (fmt or "").split(":")[-1].lower()
    if kind in ("zerodash", "fixed-zero", "fixedzero"):   # a "—" cell tagged as zero
        return 0.0
    s = text.replace(" ", "").replace(" ", "")
    s = s.replace(".", "").replace(",", ".") if "comma-decimal" in kind or kind == "numcommadecimal" else s.replace(",", "")
    return float(s)


def _units(root) -> dict[str, str]:
    out = {}
    for u in root.iter():
        if _local(u) != "unit":
            continue
        measures = lambda parent: [_text(m).split(":")[-1] for m in parent.iter() if _local(m) == "measure"]
        divide = next((c for c in u if _local(c) == "divide"), None)
        if divide is not None:
            num = next(c for c in divide if _local(c) == "unitNumerator")
            den = next(c for c in divide if _local(c) == "unitDenominator")
            out[u.get("id")] = f"{'*'.join(measures(num))}/{'*'.join(measures(den))}"
        else:
            out[u.get("id")] = "*".join(measures(u))
    return out


def _contexts(root) -> dict[str, tuple[date | None, date, str]]:
    out = {}
    for c in root.iter():
        if _local(c) != "context":
            continue
        start = end = instant = None
        dims = []
        for el in c.iter():
            name = _local(el)
            if name == "startDate":
                start = date.fromisoformat(_text(el))
            elif name == "endDate":
                end = date.fromisoformat(_text(el))
            elif name == "instant":
                instant = date.fromisoformat(_text(el))
            elif name == "explicitMember":
                dims.append(f"{el.get('dimension')}={_text(el)}")
            elif name == "typedMember":
                dims.append(f"{el.get('dimension')}={_text(el)}")
        if instant is not None:
            out[c.get("id")] = (None, instant, ";".join(sorted(dims)))
        elif end is not None:
            out[c.get("id")] = (start, end, ";".join(sorted(dims)))
    return out


def extract_facts(source: bytes | str) -> XbrlDocument:
    if isinstance(source, str):
        source = source.encode("utf-8")
    root = etree.fromstring(source, etree.XMLParser(huge_tree=True, recover=True))
    units, contexts = _units(root), _contexts(root)

    facts: dict[tuple, Fact] = {}
    skipped = 0
    fiscal_year = fiscal_period = None
    for el in root.iter():
        name = _local(el)
        if name == "nonNumeric" and el.get("name") in _DEI_FOCUS:
            if el.get("name") == "dei:DocumentFiscalYearFocus":
                m = re.search(r"\d{4}", _text(el))
                fiscal_year = int(m.group()) if m else None
            else:
                fiscal_period = _text(el).upper() or None
        if name != "nonFraction" or el.get(_XSI_NIL) == "true":
            continue
        ctx = contexts.get(el.get("contextRef"))
        unit = units.get(el.get("unitRef"))
        if ctx is None or unit is None:
            skipped += 1
            continue
        try:
            value = _number(_text(el), el.get("format")) * 10 ** int(el.get("scale") or 0)
        except ValueError:
            skipped += 1
            continue
        if el.get("sign") == "-":
            value = -value
        start, end, dimension = ctx
        fact = Fact(el.get("name"), value, unit.replace("iso4217:", ""), start, end, dimension)
        facts.setdefault((fact.concept, fact.unit, start, end, dimension), fact)
    return XbrlDocument(tuple(facts.values()), fiscal_year, fiscal_period, skipped)
