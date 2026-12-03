"""Chunkers: list[Section] -> list[Chunk]. Pure functions (no I/O, no DB, no network).

    chunk_8k(filing, sections)        one chunk per 8-K item or exhibit, no overlap; only a long one is split
    chunk_periodic(filing, sections)  10-Q / 10-K: the whole filing as one stream of paragraphs, cut into
                                      ~700-token chunks with 15% overlap; a chunk may span item boundaries

Both keep a table whole as its own chunk (with the caption line above it, split by rows with the header repeated
only if it is huge). Item 8 of a 10-K and Part I Item 1 of a 10-Q are financial statements whose numbers live in
the XBRL facts table, so their tables are left out of the index; their notes text is kept.
Every chunk carries a one-line header ("AAPL | 10-Q | period ... | filed ... | Part II, Item 1A Risk Factors")
that goes in front of the text when embedding. Token counts are an estimate (~4 characters per token) until an
embedding model is chosen; pass `count_tokens` to use the real tokenizer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable

from stockanalyst.constants import SECTOR_BY_TICKER
from stockanalyst.ingestion.parser import Section

PERIODIC_TOKENS = 700
OVERLAP = 0.15
EIGHT_K_MAX_TOKENS = 1500

_TABLE_LINE = re.compile(r"\[\[TABLE (\d+)\]\]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"(])")
# page numbers, "Table of Contents", running footers such as "Apple Inc. | Q3 2026 Form 10-Q | 5"
_NOISE = re.compile(r"^(?:\d{1,3}|table of contents|page \d+(?: of \d+)?|see accompanying notes.*|.*form 10-[kq]\s*\|\s*\d+)$", re.I)
_STATEMENT_ITEMS = {("10-K", "II-8"), ("10-Q", "I-1")}  # (form, section_id): statements are covered by XBRL facts


def count_tokens(text: str) -> int:
    return -(-len(text) // 4)


@dataclass(frozen=True)
class FilingInfo:
    accession: str
    ticker: str
    form: str                    # 8-K | 10-Q | 10-K
    filed: date | str
    period: date | str | None    # period of report


@dataclass(frozen=True)
class Chunk:
    chunk_id: str                # "{accession}:{index:04d}"
    accession: str
    ticker: str
    sector: str | None
    form: str
    filed: str
    period: str
    section_id: str              # section the chunk starts in: "II-1A", "5.02", "EX-99.1"
    section_ids: tuple[str, ...]  # every section it touches (more than one when it spans an item boundary)
    item_code: str
    title: str
    index: int                   # position within the filing
    header: str
    text: str
    token_count: int
    has_table: bool = False

    @property
    def embed_text(self) -> str:
        return f"{self.header}\n{self.text}"


@dataclass
class _Block:
    text: str
    kind: str                    # text | table
    section: int                 # index into the sections list
    tokens: int = 0


# --------------------------------------------------------------------------- text -> blocks
def _paragraphs(lines: list[str]) -> list[str]:
    """Rejoin lines that the HTML broke mid-sentence ("... a Class II director" / "of AbbVie Inc.")."""
    out: list[str] = []
    for line in (l.strip() for l in lines):
        if not line:
            continue
        if out and not _TABLE_LINE.fullmatch(line) and not _TABLE_LINE.fullmatch(out[-1]) \
                and (line[0].islower() or out[-1].endswith((",", "(", "-", "—", "$"))):
            out[-1] += " " + line
        else:
            out.append(line)
    return out


def _split_text(text: str, limit: int, tokens: Callable[[str], int]) -> list[str]:
    """Pieces of at most `limit` tokens, cut at sentence ends (at a word only for a sentence longer than the limit)."""
    pieces: list[str] = []
    cur = ""
    for sentence in _SENTENCE.split(text):
        while tokens(sentence) > limit:
            if cur:
                pieces.append(cur)
                cur = ""
            cut = sentence.rfind(" ", 0, limit * 4)
            cut = cut if cut > 0 else limit * 4
            pieces.append(sentence[:cut])
            sentence = sentence[cut:].lstrip()
        if cur and tokens(cur) + tokens(sentence) > limit:
            pieces.append(cur)
            cur = ""
        cur = f"{cur} {sentence}".strip()
    if cur:
        pieces.append(cur)
    return pieces


def _split_table(markdown: str, limit: int, tokens: Callable[[str], int]) -> list[str]:
    lines = markdown.split("\n")
    if tokens(markdown) <= limit or len(lines) <= 3:
        return [markdown]
    head, pieces, cur = lines[:2], [], []
    for row in lines[2:]:
        if cur and tokens("\n".join(head + cur + [row])) > limit:
            pieces.append("\n".join(head + cur))
            cur = []
        cur.append(row)
    if cur:
        pieces.append("\n".join(head + cur))
    return pieces


def _blocks(sections: list[Section], text_limit: int, table_limit: int, drop_tables: Callable[[Section], bool],
            tokens: Callable[[str], int]) -> list[_Block]:
    blocks: list[_Block] = []
    for i, sec in enumerate(sections):
        drop, caption = drop_tables(sec), ""
        for para in _paragraphs(sec.text.split("\n")):
            if _NOISE.match(para):
                continue
            if (m := _TABLE_LINE.fullmatch(para)):
                if not drop:
                    for piece in _split_table(sec.tables[int(m.group(1))], table_limit, tokens):
                        blocks.append(_Block(f"{caption}\n{piece}" if caption else piece, "table", i))
                caption = ""
                continue
            for piece in _split_text(para, text_limit, tokens):
                blocks.append(_Block(piece, "text", i))
            caption = para if len(para) <= 160 else ""
    for b in blocks:
        b.tokens = tokens(b.text)
    return blocks


# --------------------------------------------------------------------------- packing
def _tail(text: str, max_tokens: int, tokens: Callable[[str], int]) -> str:
    """The last whole sentences of `text` that fit in max_tokens: the overlap carried into the next chunk."""
    tail: list[str] = []
    for sentence in reversed(_SENTENCE.split(text)):
        if tokens(" ".join([sentence, *tail])) > max_tokens:
            break
        tail.insert(0, sentence)
    return " ".join(tail)


def _pack(blocks: list[_Block], limit: int, overlap_tokens: int,
          tokens: Callable[[str], int]) -> list[tuple[list[_Block], str]]:
    """Greedy packing. Returns (blocks, overlap_lead) per chunk; a table always stands alone."""
    out: list[tuple[list[_Block], str]] = []
    cur: list[_Block] = []
    lead, used = "", 0
    for b in blocks:
        if b.kind == "table":
            if cur:
                out.append((cur, lead))
            out.append(([b], ""))
            cur, lead, used = [], "", 0
            continue
        if cur and used + b.tokens > limit:
            out.append((cur, lead))
            lead = _tail("\n".join(x.text for x in cur), overlap_tokens, tokens) if overlap_tokens else ""
            cur, used = [], tokens(lead) if lead else 0
        cur.append(b)
        used += b.tokens
    if cur:
        out.append((cur, lead))
    return out


# --------------------------------------------------------------------------- chunks
def _title(sec: Section) -> str:
    title = sec.title.rstrip(".")
    return title if len(title) <= 90 else title[:87].rstrip() + "..."


def _header(filing: FilingInfo, sec: Section) -> str:
    if sec.item_code.startswith("EX-"):
        where = f"Exhibit {sec.item_code[3:]} {_title(sec)}"
    else:
        where = f"{'Part ' + sec.part + ', ' if sec.part else ''}Item {sec.item_code} {_title(sec)}"
    when = "dated" if filing.form == "8-K" else "period"
    return f"{filing.ticker} | {filing.form} | {when} {filing.period} | filed {filing.filed} | {where}"


def _make(filing: FilingInfo, sections: list[Section], packed: list[tuple[list[_Block], str]],
          tokens: Callable[[str], int]) -> list[Chunk]:
    chunks = []
    for index, (blocks, lead) in enumerate(packed):
        text = "\n".join(([lead] if lead else []) + [b.text for b in blocks])
        ids = tuple(dict.fromkeys(sections[b.section].section_id for b in blocks))
        first = sections[blocks[0].section]
        chunks.append(Chunk(
            chunk_id=f"{filing.accession}:{index:04d}", accession=filing.accession, ticker=filing.ticker,
            sector=SECTOR_BY_TICKER.get(filing.ticker), form=filing.form, filed=str(filing.filed),
            period=str(filing.period or ""), section_id=ids[0], section_ids=ids, item_code=first.item_code,
            title=first.title, index=index, header=_header(filing, first), text=text, token_count=tokens(text),
            has_table=any(b.kind == "table" for b in blocks),
        ))
    return chunks


def chunk_8k(filing: FilingInfo, sections: list[Section], max_tokens: int = EIGHT_K_MAX_TOKENS,
             tokens: Callable[[str], int] = count_tokens) -> list[Chunk]:
    """Sections are the 8-K's items plus its exhibits (see exhibits.exhibit_section). Item 9.01 is only an exhibit list."""
    sections = [s for s in sections if s.item_code != "9.01"]
    packed: list[tuple[list[_Block], str]] = []
    for i, sec in enumerate(sections):  # each item or exhibit is packed on its own: no chunk mixes two of them
        blocks = _blocks([sec], max_tokens, max_tokens, lambda s: False, tokens)
        for b in blocks:
            b.section = i
        packed += _pack(blocks, max_tokens, 0, tokens)
    return _make(filing, sections, packed, tokens)


def chunk_periodic(filing: FilingInfo, sections: list[Section], size: int = PERIODIC_TOKENS, overlap: float = OVERLAP,
                   tokens: Callable[[str], int] = count_tokens) -> list[Chunk]:
    overlap_tokens = int(size * overlap)
    blocks = _blocks(sections, size - overlap_tokens, size,
                     lambda s: (s.form, s.section_id) in _STATEMENT_ITEMS, tokens)
    return _make(filing, sections, _pack(blocks, size, overlap_tokens, tokens), tokens)


def chunk_filing(filing: FilingInfo, sections: list[Section], **kwargs) -> list[Chunk]:
    """Dispatch on form; amendments (10-K/A ...) use the same chunker as their base form."""
    base = filing.form.upper().split("/")[0]
    if base == "8-K":
        return chunk_8k(filing, sections, **kwargs)
    if base in ("10-Q", "10-K"):
        return chunk_periodic(filing, sections, **kwargs)
    raise ValueError(f"No chunker for form {filing.form!r}")
