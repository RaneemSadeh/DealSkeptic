"""Claims that are true but not useful. Small models like to fill a report with these.

- Good news, such as "controls were effective", is not a red flag. It is dropped.
- A general warning with no figure behind it ("... could materially harm our business") may still
  matter, so it stays, but at the bottom of the list.
"""

import re

GOOD_NEWS = re.compile(
    r"\b(?:is|are|was|were|remains?|remained)\s+effective\b"
    r"|\b(?:assessed|judged|found|deemed|considered)\s+(?:as\s+|to\s+be\s+)?effective\b"
    r"|\bno\s+(?:\w+\s+){0,2}material\s+weakness"
    r"|\bno\s+(?:pending|current)\b[^.]*\bmaterial"
    r"|\b(?:does|do|did)\s+not\s+(?:believe|expect)\b[^.]*\bmaterial",
    re.I,
)
WARNING = re.compile(
    r"\b(?:could|may|might)\s+(?:\w+ly\s+)*"
    r"(?:result|lead|have|cause|harm|hurt|affect|impact|restrict|disrupt|reduce|incur|expose|face|be)\b"
    r"|\bpotential(?:ly)?\b",
    re.I,
)
# A headline such as "Cash flow from operations increased".
GOOD_HEADLINE = re.compile(
    r"\b(?:cash flow|revenue|sales|income|profit|margin)s?\b.*"
    r"\b(?:increas\w*|rose|rising|grew|growth|improv\w*|higher)\b",
    re.I,
)
BUT = re.compile(r"\b(?:tax|cost|expense|not|no|risk|slow\w*|may|despite|driven|help\w*)\b", re.I)
YEAR = re.compile(r"\b(?:19|20)\d\d\b")


def same_claim(a: str, b: str) -> bool:
    """Two statements that use nearly the same words and figures."""
    left, right = (set(re.findall(r"[a-z]{4,}|\d[\d,.]*\d|\d", t.lower())) for t in (a, b))
    return bool(left | right) and len(left & right) / len(left | right) >= 0.8


def kind_of_claim(statement: str, title: str = "") -> str | None:
    """'good_news', 'general', or None when plain rules cannot tell."""
    if GOOD_NEWS.search(statement) or (GOOD_HEADLINE.search(title) and not BUT.search(title)):
        return "good_news"
    if WARNING.search(statement) and not re.search(r"\d", YEAR.sub("", statement)):
        return "general"
    return None
