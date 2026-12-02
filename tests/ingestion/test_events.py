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
    for text, (name, action) in cases.items():
        (event,) = events_of(f"<p>Item 5.02 Departure of Directors or Certain Officers.</p><p>{text}</p>")
        assert (event.officer_name, event.officer_action) == (name, action), text


def test_officer_fields_only_for_5_02():
    (event,) = events_of("<p>Item 8.01 Other Events.</p><p>On May 1, 2026, John Smith resigned.</p>")
    assert event.category == "other_event" and event.officer_name is None and event.officer_action is None
