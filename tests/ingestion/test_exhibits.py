from stockanalyst.ingestion.exhibits import exhibit_section, find_exhibit_links

TABLE = """<html><body><p>Item 9.01 Financial Statements and Exhibits.</p><table>
<tr><td>Exhibit Number</td><td>Exhibit Description</td></tr>
<tr><td>99.1</td><td><a href="adbeex991q326.htm">Press release issued on September 10, 2026</a></td></tr>
<tr><td>104</td><td>Inline XBRL cover page</td></tr></table></body></html>"""


def test_link_is_read_from_the_exhibit_table():
    assert find_exhibit_links(TABLE) == {"99.1": "adbeex991q326.htm"}


def test_exhibit_number_cell_may_say_exhibit_and_other_numbers_are_ignored():
    html = """<table><tr><td>Exhibit 99.1</td><td><a href="pr.htm">Press Release</a></td></tr>
    <tr><td>99.2</td><td><a href="slides.htm">Slides</a></td></tr></table>"""
    assert find_exhibit_links(html) == {"99.1": "pr.htm"}
    assert find_exhibit_links(html, ("99.1", "99.2")) == {"99.1": "pr.htm", "99.2": "slides.htm"}


def test_falls_back_to_a_link_named_like_the_exhibit():
    html = '<p>The release is filed as <a href="a2026q3-ex99_1.htm">Exhibit 99.1</a>.</p>'
    assert find_exhibit_links(html) == {"99.1": "a2026q3-ex99_1.htm"}
    assert find_exhibit_links("<p>No exhibits here.</p>") == {}


def test_exhibit_section_looks_like_an_8k_item():
    sec = exhibit_section("99.1", "<html><body><p>Apple reports results.</p><p>Revenue rose 16%.</p></body></html>", 3)
    assert (sec.form, sec.item_code, sec.order) == ("8-K", "EX-99.1", 3)
    assert sec.text == "Apple reports results.\nRevenue rose 16%."
