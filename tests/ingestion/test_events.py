from stockanalyst.ingestion.events import extract_events
from stockanalyst.ingestion.parser import parse_8k

COVER = "<p>UNITED STATES SECURITIES AND EXCHANGE COMMISSION</p><p>FORM 8-K</p>"


def events_of(body: str):
    return extract_events(parse_8k(f"<html><body>{COVER}{body}<p>SIGNATURE</p></body></html>"))


def test_earnings_item_flags_press_release_and_skips_exhibit_item():
    events = events_of("""<p>Item 2.02 Results of Operations and Financial Condition.</p>
    <p>On November 2, 2026, Apple issued a press release regarding its results. It is Exhibit 99.1. More detail follows.</p>
    <p>Item 9.01 Financial Statements and Exhibits.</p>
    <table><tr><td>99.1</td><td>Press release issued by Apple Inc.</td></tr>
           <tr><td>104</td><td>Inline XBRL cover page</td></tr><tr><td>x</td><td>y</td></tr></table>""")
    assert [e.item_code for e in events] == ["2.02"]  # 9.01 is not an event
    assert events[0].category == "earnings" and events[0].has_press_release
    assert events[0].summary.startswith("On November 2, 2026, Apple issued a press release")


def test_officer_fields_on_item_502():
    cases = {
        "On November 17, 2026, the Firm announced that Bregje de Best, 43, will succeed Jeremy Barnum as Chief Financial Officer.":
            ("Bregje de Best", "appointed"),
        "On November 4, 2026, Emma N. Walmsley, a director, informed the Company of her decision not to stand for re-election.":
            ("Emma N. Walmsley", "resigned"),
        "UnitedHealth announced the appointment of Madeline Bell to serve as an independent director.":
            ("Madeline Bell", "appointed"),
        "The Board approved awards of equity to the executives of the Company.": (None, "compensation"),
    }
    cases.update({
        # the earliest mention carries the full name; honorifics are dropped
        "On November 22, 2026, the Board reinstated Jen-Hsun Huang as President. Following the reinstatement of Mr. Huang, "
        "Ms. Kress will continue to serve.": ("Jen-Hsun Huang", "appointed"),
        "Honeywell announced that Dr. Udit Batra will become Chief Executive Officer.": ("Udit Batra", "appointed"),
        # later award terms mentioning termination must not turn a compensation item into a termination
        "On November 20, 2026, the Board approved special equity awards to the executives of the Company. "
        "Unvested awards are forfeited on termination of employment.": (None, "compensation"),
    })
    for text, (name, action) in cases.items():
        (event,) = events_of(f"<p>Item 5.02 Departure of Directors or Certain Officers.</p><p>{text}</p>")
        assert (event.officer_name, event.officer_action) == (name, action), text


def test_summary_skips_leading_sub_headings_but_keeps_real_sentences():
    cases = {
        "<p>Officers</p><p>On October 28, 2026, Jennifer L. Davis notified the Board.</p>": "On October 28, 2026,",
        "<p>Arrangements of Certain Officers.</p><p>On November 23, 2026, The Company announced a change.</p>": "On November 23, 2026,",
        "<p>(e)</p><p>Value Creation Awards</p><p>On November 20, 2026, the Board approved awards.</p>": "On November 20, 2026,",
        "<p>Appointment of Madeline Bell as independent director</p><p>On November 9, 2026, UnitedHealth issued a press release.</p>":
            "On November 9, 2026,",
        "<p>The Company has completed the sale.</p><p>It received $5 billion in cash.</p>": "The Company has completed the sale.",
    }
    for body, start in cases.items():
        (event,) = events_of(f"<p>Item 5.02 Departure of Directors.</p>{body}")
        assert event.summary.startswith(start), event.summary


def test_event_date_comes_from_the_items_own_sentence():
    (dated,) = events_of("<p>Item 5.02 Departure of Directors.</p><p>On November 23, 2026, the Company named a CFO.</p>")
    (undated,) = events_of("<p>Item 8.01 Other Events.</p><p>The Company announced a new product.</p>")
    assert dated.event_date.isoformat() == "2026-11-23"
    assert undated.event_date is None  # the pipeline falls back to the filing's report date


def test_officer_fields_only_for_5_02():
    (event,) = events_of("<p>Item 8.01 Other Events.</p><p>On May 1, 2026, John Smith resigned.</p>")
    assert event.category == "other_event" and event.officer_name is None and event.officer_action is None
