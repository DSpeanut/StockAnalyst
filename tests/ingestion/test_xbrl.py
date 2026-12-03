from datetime import date

from stockanalyst.ingestion.xbrl import extract_facts

IXBRL = b"""<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
 xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:us-gaap="http://fasb.org/us-gaap/2025"
 xmlns:dei="http://xbrl.sec.gov/dei/2025" xmlns:iso4217="http://www.xbrl.org/2003/iso4217"><body>
<div style="display:none"><ix:header><ix:resources>
 <xbrli:context id="q"><xbrli:entity><xbrli:identifier scheme="s">1</xbrli:identifier></xbrli:entity>
  <xbrli:period><xbrli:startDate>2026-03-29</xbrli:startDate><xbrli:endDate>2026-06-27</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="bal"><xbrli:entity><xbrli:identifier scheme="s">1</xbrli:identifier></xbrli:entity>
  <xbrli:period><xbrli:instant>2026-06-27</xbrli:instant></xbrli:period></xbrli:context>
 <xbrli:context id="seg"><xbrli:entity><xbrli:identifier scheme="s">1</xbrli:identifier><xbrli:segment>
  <xbrldi:explicitMember dimension="us-gaap:StatementBusinessSegmentsAxis">x:AmericasSegmentMember</xbrldi:explicitMember>
  </xbrli:segment></xbrli:entity>
  <xbrli:period><xbrli:startDate>2026-03-29</xbrli:startDate><xbrli:endDate>2026-06-27</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
 <xbrli:unit id="eps"><xbrli:divide><xbrli:unitNumerator><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unitNumerator>
  <xbrli:unitDenominator><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unitDenominator></xbrli:divide></xbrli:unit>
</ix:resources></ix:header></div>
<ix:nonNumeric name="dei:DocumentFiscalYearFocus" contextRef="q">2026</ix:nonNumeric>
<ix:nonNumeric name="dei:DocumentFiscalPeriodFocus" contextRef="q">Q3</ix:nonNumeric>
<table><tr><td>Net sales</td>
 <td><ix:nonFraction name="us-gaap:Revenues" contextRef="q" unitRef="usd" scale="6" decimals="-6">109,417</ix:nonFraction></td>
 <td><ix:nonFraction name="us-gaap:Revenues" contextRef="seg" unitRef="usd" scale="6">45,781</ix:nonFraction></td></tr>
 <tr><td>Other income</td>
 <td>(<ix:nonFraction name="us-gaap:NonoperatingIncomeExpense" contextRef="q" unitRef="usd" scale="6" sign="-">171</ix:nonFraction>)</td></tr>
 <tr><td>EPS</td><td><ix:nonFraction name="us-gaap:EarningsPerShareDiluted" contextRef="q" unitRef="eps">2.02</ix:nonFraction></td></tr>
 <tr><td>Assets</td><td><ix:nonFraction name="us-gaap:Assets" contextRef="bal" unitRef="usd" scale="3">383,266</ix:nonFraction></td></tr>
 <tr><td>Repeated in notes</td><td><ix:nonFraction name="us-gaap:Revenues" contextRef="q" unitRef="usd" scale="6">109,417</ix:nonFraction></td></tr>
 <tr><td>Dash</td><td><ix:nonFraction name="us-gaap:Goodwill" contextRef="bal" unitRef="usd" format="ixt:fixed-zero">&#8212;</ix:nonFraction></td></tr>
 <tr><td>Nil</td><td><ix:nonFraction name="us-gaap:Cash" contextRef="bal" unitRef="usd" xsi:nil="true"/></td></tr>
</table></body></html>"""


def facts_by_key():
    doc = extract_facts(IXBRL)
    return doc, {(f.concept.split(":")[1], f.dimension): f for f in doc.facts}


def test_scale_sign_units_and_fiscal_focus():
    doc, f = facts_by_key()
    assert (doc.fiscal_year, doc.fiscal_period) == (2026, "Q3")
    assert f[("Revenues", "")].value == 109_417_000_000 and f[("Revenues", "")].unit == "USD"
    assert f[("NonoperatingIncomeExpense", "")].value == -171_000_000
    assert f[("EarningsPerShareDiluted", "")].value == 2.02 and f[("EarningsPerShareDiluted", "")].unit == "USD/shares"
    assert f[("Goodwill", "")].value == 0


def test_periods_dimensions_dedupe_and_nil():
    doc, f = facts_by_key()
    rev = f[("Revenues", "")]
    assert (rev.period_start, rev.period_end) == (date(2026, 3, 29), date(2026, 6, 27))
    assert (f[("Assets", "")].period_start, f[("Assets", "")].period_end) == (None, date(2026, 6, 27))
    assert f[("Revenues", "us-gaap:StatementBusinessSegmentsAxis=x:AmericasSegmentMember")].value == 45_781_000_000
    assert sum(1 for x in doc.facts if x.concept == "us-gaap:Revenues" and x.dimension == "") == 1  # repeat kept once
    assert ("Cash", "") not in f  # xsi:nil
