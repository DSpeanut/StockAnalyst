from stockanalyst.ingestion.parser import parse_8k, parse_10k, parse_10q, parse_filing

COVER = "<p>UNITED STATES SECURITIES AND EXCHANGE COMMISSION</p><p>FORM 8-K</p>"


def test_8k_item_body_and_signature_cut():
    html = f"""<html><body>{COVER}
    <p><span>Item 5.02.</span> Departure of Directors or Certain Officers.</p>
    <p>(b) On November 4, 2026, a director informed the Company of her decision.</p>
    <p>SIGNATURE</p><p>Pursuant to the requirements...</p></body></html>"""
    secs = parse_8k(html)
    assert [s.item_code for s in secs] == ["5.02"]
    assert secs[0].title.startswith("Departure of Directors")
    assert "informed the Company" in secs[0].text
    assert "Pursuant to the requirements" not in secs[0].text
    assert "FORM 8-K" not in secs[0].text  # cover page dropped


def test_8k_title_on_next_line_and_multiple_items():
    html = f"""<html><body>{COVER}
    <p>Item 2.02</p><p>Results of Operations and Financial Condition.</p><p>Revenue grew.</p>
    <p>Item 9.01</p><p>Financial Statements and Exhibits.</p><p>SIGNATURES</p></body></html>"""
    secs = parse_8k(html)
    assert [(s.item_code, s.title) for s in secs] == [
        ("2.02", "Results of Operations and Financial Condition."),
        ("9.01", "Financial Statements and Exhibits."),
    ]
    assert secs[0].text == "Revenue grew."


def test_8k_item_headings_inside_table_and_split_label():
    html = f"""<html><body>{COVER}
    <table><tr><td>Item 2.02</td><td>Results of Operations.</td></tr>
           <tr><td>Item 7.01</td><td>Regulation FD Disclosure.</td></tr>
           <tr><td>Item 9.01</td><td>Exhibits.</td></tr></table>
    <p>Body text.</p><p>SIGNATURE</p></body></html>"""
    assert [s.item_code for s in parse_8k(html)] == ["2.02", "7.01", "9.01"]
    split = f"<html><body>{COVER}<p>Item</p><p>5.02</p><p>Departure of Directors.</p><p>text</p><p>SIGNATURE</p></body></html>"
    assert [s.item_code for s in parse_8k(split)] == ["5.02"]


def test_8k_table_of_contents_does_not_duplicate_items():
    html = f"""<html><body>{COVER}
    <p>Table of Contents</p>
    <p>Item 2.02 Results of Operations and Financial Condition. 3</p>
    <p>Item 9.01 Financial Statements and Exhibits. 3</p>
    <p>Item 2.02 Results of Operations and Financial Condition.</p>
    <p>On October 29, 2026, the company announced its third quarter results.</p>
    <p>Item 9.01 Financial Statements and Exhibits.</p><p>(d) Exhibits.</p>
    <p>SIGNATURES</p></body></html>"""
    secs = parse_8k(html)
    assert [s.item_code for s in secs] == ["2.02", "9.01"]
    assert "third quarter results" in secs[0].text
    assert secs[1].text == "(d) Exhibits."  # not the longer table-of-contents leftovers


PERIODIC = """<html><body>
<table><tr><td>Item 1.</td><td>Financial Statements</td><td>3</td></tr>
       <tr><td>Item 2.</td><td>MD&amp;A</td><td>9</td></tr>
       <tr><td>Item 1A.</td><td>Risk Factors</td><td>20</td></tr></table>
<p>PART I - FINANCIAL INFORMATION</p>
<p><span>Item 1.</span><span>&nbsp;Financial Statements</span></p>
<p>Statements follow.</p>
<table><tr><td>Revenue</td><td>$</td><td>100</td><td>$</td><td>90</td></tr>
       <tr><td>Cost</td><td>$</td><td>(40</td><td>)</td><td>$</td><td>(35</td><td>)</td></tr>
       <tr><td>Net</td><td>$</td><td>60</td><td>$</td><td>55</td></tr></table>
<p>Page 1 header: Item 1</p>
<p>Item 2. Management's Discussion and Analysis</p><p>Sales rose. See Item 1A of this report.</p>
<p>PART II - OTHER INFORMATION</p>
<p>Item 1. Legal Proceedings</p><p>None.</p>
<p>Item 1A. Risk Factors</p><p>Risks exist.</p>
<p>SIGNATURE</p><p>Signed by CFO.</p></body></html>"""


def test_10q_skips_toc_tracks_parts_and_extracts_tables():
    secs = parse_10q(PERIODIC)
    assert [s.section_id for s in secs] == ["I-1", "I-2", "II-1", "II-1A"]
    fin = secs[0]
    assert "Statements follow." in fin.text and "[[TABLE 0]]" in fin.text
    assert len(fin.tables) == 1 and "| Revenue | $100 | $90 |" in fin.tables[0]
    assert "Item 1A of this report" in secs[1].text  # cross-reference is not a heading
    assert "Signed by CFO" not in secs[-1].text


GRID = """<html><body><p>Item 1. Financial Statements</p>
<table>
<tr>""" + "<td></td>" * 15 + """</tr>
<tr><td colspan="3"></td><td colspan="6">Three Months Ended</td><td colspan="6">Nine Months Ended</td></tr>
<tr><td colspan="3"></td><td colspan="3">June 27, 2026</td><td colspan="3">June 28, 2025</td>
    <td colspan="3">June 27, 2026</td><td colspan="3">June 28, 2025</td></tr>
<tr><td colspan="3">Net sales:</td></tr>
<tr><td colspan="3">Products</td><td>$</td><td>78,678</td><td></td><td>$</td><td>66,613</td><td></td>
    <td>$</td><td>272,629</td><td></td><td>$</td><td>233,287</td><td></td></tr>
<tr><td colspan="3">Services</td><td colspan="2">30,739</td><td></td><td colspan="2">27,423</td><td></td>
    <td colspan="2">91,728</td><td></td><td colspan="2">80,408</td><td></td></tr>
<tr><td colspan="3">Change</td><td colspan="2">(5</td><td>)%</td><td colspan="2">12%</td><td></td>
    <td colspan="2">&mdash;</td><td></td><td colspan="2">3%</td><td></td></tr>
</table><p>SIGNATURE</p></body></html>"""


def test_colspan_grid_aligns_stacked_headers_with_values():
    (table,) = parse_10q(GRID)[0].tables
    lines = table.split("\n")
    assert lines[0] == ("|  | Three Months Ended June 27, 2026 | Three Months Ended June 28, 2025"
                        " | Nine Months Ended June 27, 2026 | Nine Months Ended June 28, 2025 |")
    assert "| Net sales: |  |  |  |  |" in lines
    assert "| Products | $78,678 | $66,613 | $272,629 | $233,287 |" in lines
    assert "| Services | 30,739 | 27,423 | 91,728 | 80,408 |" in lines
    assert "| Change | (5)% | 12% | — | 3% |" in lines


def test_10k_derives_part_from_item_number():
    html = """<html><body><p>Item 1. Business</p><p>We make things.</p>
    <p>Item 1A. Risk Factors</p><p>Many risks.</p>
    <p>Item 7. Management's Discussion</p><p>Discussion.</p>
    <p>SIGNATURES</p></body></html>"""
    assert [s.section_id for s in parse_10k(html)] == ["I-1", "I-1A", "II-7"]


def test_dispatcher_and_amendments():
    html = f"<html><body>{COVER}<p>Item 8.01 Other Events.</p><p>x</p><p>SIGNATURE</p></body></html>"
    assert parse_filing("8-K/A", html)[0].item_code == "8.01"
    try:
        parse_filing("S-1", html)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")
