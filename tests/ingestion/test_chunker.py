import pytest

from stockanalyst.ingestion.chunker import FilingInfo, chunk_8k, chunk_filing, chunk_periodic, count_tokens
from stockanalyst.ingestion.parser import Section

Q = FilingInfo("0000320193-26-000020", "AAPL", "10-Q", "2026-07-31", "2026-06-27")
K8 = FilingInfo("0000320193-26-000024", "AAPL", "8-K", "2026-11-02", "2026-11-02")


def sentences(n: int, start: int = 0) -> str:
    return " ".join(f"Sentence number {i} says that revenue grew in the quarter." for i in range(start, start + n))


def sec(item, text, part="I", title="Title", tables=(), form="10-Q", order=0):
    return Section(form, item, title, text, order, part, tuple(tables))


# ------------------------------------------------------------------ 8-K
def test_8k_one_chunk_per_item_and_the_exhibit_list_is_skipped():
    sections = [sec("2.02", "On November 2, 2026, Apple issued a press release.", "", "Results of Operations.", form="8-K"),
                sec("9.01", "(d) Exhibits.\n[[TABLE 0]]", "", "Financial Statements and Exhibits.", ["| a | b |"], form="8-K")]
    chunks = chunk_8k(K8, sections)
    assert [c.section_id for c in chunks] == ["2.02"]
    assert chunks[0].header == "AAPL | 8-K | dated 2026-11-02 | filed 2026-11-02 | Item 2.02 Results of Operations"
    assert chunks[0].text == "On November 2, 2026, Apple issued a press release."
    assert chunks[0].embed_text == chunks[0].header + "\n" + chunks[0].text
    assert chunks[0].sector == "Information Technology"


def test_8k_long_exhibit_splits_without_overlap_and_never_mixes_with_an_item():
    item = sec("2.02", "Apple announced results.", "", "Results", form="8-K")
    paragraphs = [f"Paragraph {i}. " + sentences(8, i * 10) for i in range(30)]
    exhibit = Section("8-K", "EX-99.1", "Press release", "\n".join(paragraphs), 1)
    chunks = chunk_8k(K8, [item, exhibit], max_tokens=500)
    assert chunks[0].section_id == "2.02" and chunks[0].section_ids == ("2.02",)
    press = [c for c in chunks if c.section_id == "EX-99.1"]
    assert len(press) > 3 and all(c.token_count <= 500 for c in press)
    assert press[0].header.endswith("Exhibit 99.1 Press release")
    assert "\n".join(c.text for c in press) == "\n".join(paragraphs)  # nothing repeated, nothing lost


# ------------------------------------------------------------------ 10-Q / 10-K
def test_periodic_chunks_stay_under_700_tokens_and_are_well_filled():
    text = "\n".join(sentences(4, i * 4) for i in range(60))  # 60 paragraphs of 4 sentences
    chunks = chunk_periodic(Q, [sec("2", text, title="Management's Discussion")])
    assert len(chunks) > 5 and all(c.token_count <= 700 for c in chunks)
    assert sum(c.token_count for c in chunks[:-1]) / (len(chunks) - 1) > 550


def test_overlap_is_the_last_15_percent_of_the_previous_chunk():
    text = "\n".join(sentences(1, i) for i in range(400))  # one-sentence paragraphs
    chunks = chunk_periodic(Q, [sec("2", text)])
    assert len(chunks) > 5
    for prev, nxt in zip(chunks, chunks[1:]):
        lead = nxt.text.split("\n")[0]  # the carried sentences come first, as one line
        assert prev.text.replace("\n", " ").endswith(lead)
        assert 0.05 * 700 <= count_tokens(lead) <= 0.15 * 700


def test_chunks_span_item_boundaries_and_the_header_names_the_first_item():
    a = sec("2", "Revenue grew in the quarter.", part="I", title="Management's Discussion")
    b = sec("3", "Market risk did not change.", part="I", title="Market Risk", order=1)
    (chunk,) = chunk_periodic(Q, [a, b])
    assert chunk.section_id == "I-2" and chunk.section_ids == ("I-2", "I-3")
    assert "Revenue grew in the quarter.\nMarket risk did not change." == chunk.text
    assert chunk.header == "AAPL | 10-Q | period 2026-06-27 | filed 2026-07-31 | Part I, Item 2 Management's Discussion"


def test_a_table_stands_alone_with_its_caption_and_splits_by_rows_with_the_header_repeated():
    rows = "\n".join(f"| Product {i} | {i * 10} | {i * 20} |" for i in range(200))
    table = "| Segment | 2026 | 2025 |\n| --- | --- | --- |\n" + rows
    section = sec("2", "Sales rose.\nNet sales by segment (in millions)\n[[TABLE 0]]\nServices grew most.", tables=[table])
    chunks = chunk_periodic(Q, [section], size=300)
    tables = [c for c in chunks if c.has_table]
    assert len(tables) > 1 and all(c.token_count <= 300 + 20 for c in tables)
    assert tables[0].text.startswith("Net sales by segment (in millions)\n| Segment | 2026 | 2025 |")
    assert all("| Segment | 2026 | 2025 |" in c.text for c in tables)
    assert all("Sales rose." not in c.text and "Services grew" not in c.text for c in tables)
    assert any("Sales rose." in c.text for c in chunks) and any("Services grew most." in c.text for c in chunks)


def test_financial_statement_tables_are_left_out_but_notes_text_and_other_tables_stay():
    stmt = sec("1", "CONDENSED STATEMENTS OF OPERATIONS\n[[TABLE 0]]\nNote 1 describes the basis of presentation.",
               tables=["| Net sales | 109 |\n| --- | --- |\n| x | 1 |"])
    mdna = sec("2", "Segment results\n[[TABLE 0]]", tables=["| Americas | 45 |\n| --- | --- |\n| y | 2 |"], order=1)
    chunks = chunk_periodic(Q, [stmt, mdna])
    blob = "\n".join(c.text for c in chunks)
    assert "Net sales | 109" not in blob and "Note 1 describes the basis" in blob
    assert "Americas | 45" in blob
    k = FilingInfo("0000320193-26-000026", "AAPL", "10-K", "2026-11-03", "2026-09-26")
    item8 = Section("10-K", "8", "Financial Statements", "Statements\n[[TABLE 0]]\nNotes text.", 0, "II", ("| a | 1 |\n| - | - |\n| b | 2 |",))
    assert "| a | 1 |" not in "\n".join(c.text for c in chunk_periodic(k, [item8]))


def test_page_furniture_is_dropped_and_broken_lines_are_rejoined():
    text = ("On October 28, 2026, Jennifer Davis, a Class II director\nof AbbVie Inc. notified the Board.\n"
            "Apple Inc. | Q3 2026 Form 10-Q | 5\nTable of Contents\n12\nThe next paragraph starts here.")
    (chunk,) = chunk_periodic(Q, [sec("5", text)])
    assert chunk.text == ("On October 28, 2026, Jennifer Davis, a Class II director of AbbVie Inc. notified the Board.\n"
                          "The next paragraph starts here.")


def test_a_paragraph_longer_than_the_limit_is_split_at_sentence_ends():
    chunks = chunk_periodic(Q, [sec("1A", sentences(200))], size=300)
    assert len(chunks) > 3 and all(c.token_count <= 300 for c in chunks)
    assert all(c.text.rstrip().endswith(".") for c in chunks)


def test_chunk_ids_and_dispatch():
    chunks = chunk_filing(Q, [sec("2", "\n".join(sentences(1, i) for i in range(400)))])
    assert [c.chunk_id for c in chunks[:2]] == ["0000320193-26-000020:0000", "0000320193-26-000020:0001"]
    assert [c.index for c in chunks] == list(range(len(chunks)))
    amended = FilingInfo("x", "AAPL", "10-K/A", "2026-12-01", "2026-09-26")
    assert chunk_filing(amended, [Section("10-K", "1", "Business", "We make phones.", 0, "I")])[0].form == "10-K/A"
    with pytest.raises(ValueError):
        chunk_filing(FilingInfo("x", "AAPL", "S-1", "2026-01-01", None), [])
