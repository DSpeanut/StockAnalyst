"""Filing parsers: HTML -> list[Section]. Pure functions (no I/O, no DB, no network).

    parse_8k(html)    8-K: one Section per "Item N.NN" (text before the first item = cover page, dropped)
    parse_10q(html)   10-Q: Part I / Part II items
    parse_10k(html)   10-K: Items 1..16
    parse_filing(form, html)   dispatcher (amendments 10-K/A, 10-Q/A, 8-K/A map to the same parsers)

Tables are pulled out of the text: the text keeps a "[[TABLE k]]" marker and `Section.tables` holds the
markdown, so the chunker can keep tables intact. Numeric facts come from XBRL (xbrl.py), not these tables.
"""
from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, NavigableString, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)


@dataclass(frozen=True)
class Section:
    form: str          # 8-K | 10-Q | 10-K
    item_code: str     # "5.02" (8-K) or "1A", "7" (10-K/10-Q)
    title: str
    text: str          # plain text; tables replaced by [[TABLE k]] markers
    order: int         # position within the filing
    part: str = ""     # "I", "II"... for 10-Q / 10-K, empty for 8-K
    tables: tuple[str, ...] = field(default=())  # markdown tables referenced by [[TABLE k]]

    @property
    def section_id(self) -> str:
        """Unique within a filing (10-Q has Item 1 in both Part I and Part II)."""
        return f"{self.part}-{self.item_code}" if self.part else self.item_code


# --------------------------------------------------------------------------- HTML -> text
_BLOCK_TAGS = ["p", "div", "tr", "li", "ul", "ol", "br", "hr", "section", "article", "center",
               "blockquote", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "title"]
_WS = re.compile(r"[ \t\r\f\v    ​]+")
_TABLE_MARK = re.compile(r"\[\[TABLE (\d+)\]\]")
_ITEM_CELL_8K = re.compile(r"^item\s*\d{1,2}\.\d{2}\b", re.I)
_PAREN_PAD = re.compile(r"(?<=\()\s+|\s+(?=\))")


def _clean(s: str) -> str:
    return _WS.sub(" ", s).strip()


def _cell_text(td) -> str:
    return _PAREN_PAD.sub("", _clean(td.get_text(" ")))  # "( 171 )" -> "(171)"


def _glue(cells: list[list]) -> list[list]:
    """Glue "$", "%" and ")" cells onto their neighbours. Cells are [start_col, end_col, text]."""
    merged: list[list] = []
    for start, end, text in cells:
        if merged and text in (")", "%", ")%"):
            merged[-1][1:] = [end, merged[-1][2] + text]
        elif merged and merged[-1][2] == "$":
            merged[-1][1:] = [end, f"${text}"]
        else:
            merged.append([start, end, text])
    return merged


def _is_value(text: str) -> bool:
    core = text.strip("$()% ").replace(",", "")
    return bool(core) and (core.replace(".", "", 1).isdigit() or core.lower() in {"—", "–", "-", "nm", "n/m"})


def _colspan(td) -> int:
    try:
        return max(1, int(td.get("colspan") or 1))
    except ValueError:
        return 1


def _grid_rows(tbl) -> list[list[str]] | None:
    """Rebuild a table from its colspan grid so multi-column headers line up with the values below them.

    Inline-XBRL statements lay numbers out on a fine grid (spacer cells, "$" cells, colspan headers), so
    dropping empty cells shifts everything. A value column is the union of the grid cells that numbers
    occupy; a header cell is repeated over each value column it spans and stacked header rows are joined
    ("Three Months Ended June 27, 2026"). Returns None when the table has no usable grid.
    """
    grid = []
    for tr in tbl.find_all("tr"):
        col, cells = 0, []
        for td in tr.find_all(["td", "th"]):
            span, text = _colspan(td), _cell_text(td)
            if text:
                cells.append([col, col + span - 1, text])
            col += span
        if cells:
            grid.append(_glue(cells))

    spans = sorted((c[0], c[1]) for cells in grid for c in cells if _is_value(c[2]))
    columns: list[list[int]] = []
    for start, end in spans:  # overlapping number cells belong to the same value column
        if columns and start <= columns[-1][1]:
            columns[-1][1] = max(columns[-1][1], end)
        else:
            columns.append([start, end])
    if len(columns) < 2:
        return None

    def targets(start: int, end: int) -> list[int]:
        hit = [i for i, (s, e) in enumerate(columns) if start <= e and end >= s]
        if len(hit) == len(columns) and start < columns[0][0]:  # full-width section label such as "ASSETS:"
            return []
        if hit:
            return hit
        return [] if end < columns[0][0] else [min(range(len(columns)), key=lambda i: abs(columns[i][0] - start))]

    labelled = []  # (label, per-column texts, is_header)
    seen_value = False
    for cells in grid:
        label, texts = [], [[] for _ in columns]
        for start, end, text in cells:
            hit = targets(start, end)
            if not hit:
                label.append(text)
            for i in hit:
                texts[i].append(text)
        has_value = any(_is_value(c[2]) for c in cells)
        labelled.append((" ".join(label), texts, not seen_value and not has_value and any(texts)))
        seen_value = seen_value or has_value

    def join(parts: list[str]) -> str:
        return " ".join(p for i, p in enumerate(parts) if i == 0 or p != parts[i - 1])

    headers = [r for r in labelled if r[2]]
    rows = []
    if headers:  # stacked header rows collapse into one
        rows.append([join([r[0] for r in headers if r[0]]),
                     *(join([t for r in headers for t in r[1][i]]) for i in range(len(columns)))])
    rows += [[label, *(join(t) for t in texts)] for label, texts, is_header in labelled if not is_header]
    return rows


def _table_rows(tbl) -> list[list[str]]:
    if tbl.find(["td", "th"], colspan=lambda v: v and v.strip() not in ("", "1")):
        if (rows := _grid_rows(tbl)) is not None:
            return rows
    rows = []
    for tr in tbl.find_all("tr"):
        cells = _glue([[0, 0, _cell_text(td)] for td in tr.find_all(["td", "th"]) if _cell_text(td)])
        if cells:
            rows.append([c[2] for c in cells])
    return rows


def _to_markdown(rows: list[list[str]]) -> str:
    width = max(len(r) for r in rows)
    lines = []
    for i, r in enumerate(rows):
        lines.append("| " + " | ".join(r + [""] * (width - len(r))) + " |")
        if i == 0:
            lines.append("|" + " --- |" * width)
    return "\n".join(lines)


def html_to_text(html: str) -> tuple[str, list[str]]:
    """Return (text, tables). Layout tables are flattened to text; data tables become [[TABLE k]] markers."""
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style"]):
        t.decompose()
    for t in soup.find_all(style=re.compile(r"display:\s*none", re.I)):  # inline-XBRL header etc.
        t.decompose()

    tables: list[str] = []
    for tbl in soup.find_all("table"):
        if tbl.find_parent("table") is not None or tbl.parent is None:
            continue
        rows = _table_rows(tbl)
        if not rows:
            tbl.decompose()
        elif (len(rows) <= 2 or max(len(r) for r in rows) <= 1
              or any(_ITEM_CELL_8K.match(r[0]) for r in rows)):
            # layout table (one-cell box, or 8-K "Item 2.02 | Results of..." heading rows): keep as plain text
            tbl.replace_with(NavigableString("\n" + "\n".join(" ".join(r) for r in rows) + "\n"))
        else:
            tables.append(_to_markdown(rows))
            tbl.replace_with(NavigableString(f"\n[[TABLE {len(tables) - 1}]]\n"))

    for el in soup.find_all(_BLOCK_TAGS):
        el.insert_before("\n")
        el.insert_after("\n")
    lines = [_clean(l) for l in soup.get_text("").split("\n")]
    return "\n".join(l for l in lines if l), tables


def _lines_and_tables(html: str) -> tuple[list[str], list[str]]:
    text, tables = html_to_text(html)
    return text.split("\n"), tables


# --------------------------------------------------------------------------- section splitting
_SIGNATURE = re.compile(r"^signatures?\.?$", re.I)
_PART = re.compile(r"^part\s+(iv|iii|ii|i)\b\s*(?:[.:—–\-]|$)", re.I)
_ITEM_8K = re.compile(r"^item\s*(\d{1,2}\.\d{2})\b[\s.:—–\-]*(.*)$", re.I)
_ITEM_PERIODIC = re.compile(
    r"^items?\s+(\d{1,2}[A-C]?)(?:\s+and\s+\d{1,2}[A-C]?)?\b\s*[.:—–\-]?\s*(\S.*)$", re.I)


def _tenk_part(code: str) -> str:
    n = int(re.match(r"\d+", code).group())
    return "I" if n <= 4 else "II" if n <= 9 else "III" if n <= 14 else "IV"


def _finish(form: str, headings: list[dict], lines: list[str], tables: list[str], end: int,
            dedupe: bool) -> list[Section]:
    for h, nxt in zip(headings, headings[1:] + [{"line": end}]):
        h["body"] = lines[h["line"] + 1 + h.get("skip", 0): nxt["line"]]
    if dedupe:  # table-of-contents / running headers repeat an item: keep the one with the longest body
        best: dict[str, dict] = {}
        for h in headings:
            key = f"{h['part']}-{h['code']}"
            if key not in best or len("\n".join(h["body"])) > len("\n".join(best[key]["body"])):
                best[key] = h
        headings = sorted(best.values(), key=lambda h: h["line"])

    out = []
    for order, h in enumerate(headings):
        text = "\n".join(h["body"]).strip()
        used = sorted({int(m) for m in _TABLE_MARK.findall(text)})
        remap = {old: new for new, old in enumerate(used)}
        text = _TABLE_MARK.sub(lambda m: f"[[TABLE {remap[int(m.group(1))]}]]", text)
        out.append(Section(form, h["code"], h["title"], text, order, h["part"],
                           tuple(tables[i] for i in used)))
    return out


def _end_line(lines: list[str], last_heading_line: int) -> int:
    sigs = [i for i, l in enumerate(lines) if _SIGNATURE.match(l) and i > last_heading_line]
    return sigs[-1] if sigs else len(lines)


def _join_split_item_labels(lines: list[str]) -> list[str]:
    """Some filings put "Item" and "2.02" in separate cells/blocks; rejoin them."""
    out: list[str] = []
    for line in lines:
        if out and re.fullmatch(r"item", out[-1], re.I) and re.match(r"\d{1,2}\.\d{2}\b", line):
            out[-1] = f"Item {line}"
        else:
            out.append(line)
    return out


def parse_8k(html: str) -> list[Section]:
    lines, tables = _lines_and_tables(html)
    lines = _join_split_item_labels(lines)
    headings = []
    for i, line in enumerate(lines):
        m = _ITEM_8K.match(line)
        if not m:
            continue
        title, skip = m.group(2).strip(), 0
        if not title and i + 1 < len(lines) and not _ITEM_8K.match(lines[i + 1]):
            title, skip = lines[i + 1], 1  # title sits on the next line
        headings.append({"line": i, "code": m.group(1), "title": title, "part": "", "skip": skip})
    if not headings:
        return []
    # some 8-Ks open with a table of contents listing every item; the real heading is the last occurrence
    headings = sorted({h["code"]: h for h in headings}.values(), key=lambda h: h["line"])
    return _finish("8-K", headings, lines, tables, _end_line(lines, headings[-1]["line"]), dedupe=False)


def _parse_periodic(form: str, html: str) -> list[Section]:
    lines, tables = _lines_and_tables(html)
    headings, part = [], ""
    for i, line in enumerate(lines):
        if len(line) < 120 and (pm := _PART.match(line)):
            part = pm.group(1).upper()
            continue
        m = _ITEM_PERIODIC.match(line)
        # real headings have a capitalised title; this skips bare TOC/running-header lines and
        # cross-references such as "Item 1A of this report ..."
        if m and m.group(2)[0].isupper() and len(line) < 200:
            code = m.group(1).upper()
            # 10-K item numbers are unique, so derive the part from the number (Part lines are not always present)
            headings.append({"line": i, "code": code, "title": m.group(2).strip(),
                             "part": _tenk_part(code) if form == "10-K" else part})
    if not headings:
        return []
    return _finish(form, headings, lines, tables, _end_line(lines, headings[-1]["line"]), dedupe=True)


def parse_10q(html: str) -> list[Section]:
    return _parse_periodic("10-Q", html)


def parse_10k(html: str) -> list[Section]:
    return _parse_periodic("10-K", html)


def parse_filing(form: str, html: str) -> list[Section]:
    base = form.upper().split("/")[0]
    parsers = {"8-K": parse_8k, "10-Q": parse_10q, "10-K": parse_10k}
    if base not in parsers:
        raise ValueError(f"No parser for form {form!r}")
    return parsers[base](html)
