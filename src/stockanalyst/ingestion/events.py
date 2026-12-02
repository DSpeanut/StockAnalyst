"""8-K events: list[Section] -> list[Event]. Pure functions (no I/O, no DB, no network).

One event per 8-K item. Item 9.01 (exhibit list) is not an event; it only tells us whether a press release
(Exhibit 99.1) accompanies the filing. Summaries are extractive (the item's opening sentences), and the officer
fields for Item 5.02 are pattern-based best effort: when no pattern fits they stay None.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from stockanalyst.ingestion.parser import Section

CATEGORY = {
    "1.01": "agreement", "1.02": "agreement", "1.03": "bankruptcy", "1.05": "cybersecurity",
    "2.01": "acquisition_disposition", "2.02": "earnings", "2.03": "debt", "2.04": "debt", "2.05": "restructuring",
    "2.06": "impairment", "3.01": "listing", "3.02": "equity_sale", "3.03": "shareholder_rights",
    "4.01": "auditor", "4.02": "restatement", "5.01": "control_change", "5.02": "leadership", "5.03": "governance",
    "5.04": "plan_blackout", "5.05": "governance", "5.07": "shareholder_vote", "5.08": "governance",
    "7.01": "reg_fd", "8.01": "other_event",
}

_TABLE_MARK = re.compile(r"\[\[TABLE \d+\]\]")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"(])")
_NAME = r"([A-Z][\w'’.-]+(?: (?:[A-Z]\.|[A-Z][\w'’-]+|de|van|von|der|da|del|la)){1,3})"
_NAME_PATTERNS = [
    re.compile(r"(?:appointment|election|resignation|retirement|departure|termination|reinstatement) of " + _NAME),
    re.compile(r"(?:appointed|elected|named|reinstated|hired|promoted) " + _NAME + r"\b"),
    re.compile(r"announced that " + _NAME + r"\b"),
    re.compile(r"On [A-Z][a-z]+ \d{1,2}, \d{4}, " + _NAME + r"[ ,]"),
]
_NOT_A_NAME = re.compile(r"\b(Chief|Executive|Officer|President|Board|Director|Directors|Company|Committee|Chairman|"
                         r"Chair|Corporation|Inc|Incorporated|The|Effective|Following|Class|Audit|Item)\b")
_ACTIONS = [  # first match wins
    ("terminated", re.compile(r"\b(?:terminat\w+|removed|dismissed)\b", re.I)),
    ("resigned", re.compile(r"\b(?:resign\w*|step(?:s|ping)? down|decision not to stand|not to stand for re-?election)\b", re.I)),
    ("retired", re.compile(r"\bretir\w+\b", re.I)),
    ("appointed", re.compile(r"\b(?:appoint\w+|elected|named|reinstat\w+|will succeed|join(?:s|ed)? the board)\b", re.I)),
    ("compensation", re.compile(r"\b(?:award|grant|compensation|bonus|equity incentive)\w*\b", re.I)),
]


@dataclass(frozen=True)
class Event:
    item_code: str
    category: str | None
    summary: str
    officer_name: str | None = None
    officer_action: str | None = None
    has_press_release: bool = False


def _summary(text: str, limit: int = 400) -> str:
    flat = re.sub(r"\s+", " ", _TABLE_MARK.sub(" ", text)).strip()
    out = ""
    for sentence in _SENTENCE_END.split(flat):
        if out and len(out) + len(sentence) > limit:
            break
        out = f"{out} {sentence}".strip()
        if len(out) >= limit // 2:
            break
    return out[:limit].rstrip()


def _officer(text: str) -> tuple[str | None, str | None]:
    flat = re.sub(r"\s+", " ", _TABLE_MARK.sub(" ", text))
    action = next((name for name, pat in _ACTIONS if pat.search(flat)), None)
    for pat in _NAME_PATTERNS:
        for m in pat.finditer(flat):
            name = m.group(1).strip(" .,")
            if not _NOT_A_NAME.search(name):
                return name, action
    return None, action


def has_press_release(sections: list[Section]) -> bool:
    for s in sections:
        blob = " ".join([s.text, *s.tables])
        if "99.1" in blob and re.search(r"press release", blob, re.I):
            return True
    return False


def extract_events(sections: list[Section]) -> list[Event]:
    press = has_press_release(sections)
    events = []
    for s in sections:
        if s.item_code == "9.01":
            continue
        name, action = _officer(s.text) if s.item_code == "5.02" else (None, None)
        events.append(Event(s.item_code, CATEGORY.get(s.item_code), _summary(s.text), name, action, press))
    return events
