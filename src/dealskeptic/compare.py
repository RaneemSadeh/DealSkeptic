"""Year-on-year comparison: what is new, worse, unchanged or gone. Rules in code, no model."""

import re

from .companies import get_company
from .models import Evidence, Finding, KeyFigure, YearChange
from .numbers import AMOUNT, PERCENT, SCALE, _to_float

LEVEL = {"low": 1, "medium": 2, "high": 3}
# For these figures a rise is bad news. For the others a fall is.
RISE_IS_BAD = {
    "inventory",
    "receivables",
    "long_term_debt",
    "goodwill_impairment",
    "restructuring",
    "interest_expense",
    "capital_expenditure",
    "current_liabilities",
    "payables",
}
MATERIAL = 0.05  # changes under 5% count as unchanged
MATCH_SCORE = 0.71  # on the two tuning companies, wrong pairs scored up to 0.70
# How many of last year's words must come back for a risk to count as "still there". Measured on
# Cirrus Logic: the same risk a year later scores above these, unrelated passages mostly below.
SAME_PASSAGE = 0.6
SAME_CLAIM = 0.75
COMMON = set(
    re.findall(
        r"\w+",
        """company fiscal year years with from that this which could have been were they these
        compared increase increased decrease decreased approximately creating indicating potential
        risk risks thousand million percent during ended""",
    )
)
KEY_FIGURES = {
    "revenue": "Revenue",
    "gross_profit": "Gross profit",
    "operating_income": "Operating income",
    "net_income": "Net income",
    "operating_cash_flow": "Operating cash flow",
    "inventory": "Inventory",
    "long_term_debt": "Long-term debt",
    "cash": "Cash",
}


def key_figures(ticker: str, facts: dict) -> list[KeyFigure]:
    company = get_company(ticker)
    now, before = company.latest, company.previous
    result = []
    for metric, label in KEY_FIGURES.items():
        years = facts["metrics"].get(metric, {})
        current = years.get(now.period_end)
        previous = years.get(before.period_end) if before else None
        if not current:
            continue
        old = previous["value"] if previous else None
        change = (current["value"] - old) / abs(old) * 100 if old else None
        result.append(
            KeyFigure(
                metric=metric,
                label=label,
                current=current["value"],
                previous=old,
                change_pct=round(change, 1) if change is not None else None,
            )
        )
    return result


def _amounts(text: str) -> set[float]:
    found = {
        round(_to_float(m.group(1)) * SCALE.get(f"{(m.group(2) or '').lower()}s", 1), 2)
        for m in AMOUNT.finditer(text)
    }
    return found | {_to_float(m.group(1)) for m in PERCENT.finditer(text)}


def words_of(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", text.lower()))


def share(words: set[str], other: set[str]) -> float:
    return len(words & other) / len(words) if words else 0.0


def similarity(a: Finding, b: Finding, cosine: float) -> float:
    """Meaning first, plus a little for shared words in the title."""
    left, right = words_of(a.title), words_of(b.title)
    common = len(left & right) / len(left | right) if left | right else 0
    return 0.85 * cosine + 0.15 * common


def _official_move(finding: Finding, facts: dict) -> tuple[str, float] | None:
    """How the first official figure in a claim moved from last year to this year."""
    company = get_company(finding.company)
    if not company.previous:
        return None
    matched = {c.sec_value for c in finding.checks if c.source == "sec" and c.status == "match"}
    for figure in finding.figures:
        years = facts["metrics"].get(figure.metric, {})
        end = company.period_end(figure.fiscal_year)
        if figure.fiscal_year != finding.fiscal_year or end not in years:
            continue
        if years[end]["value"] not in matched:
            continue
        new, old = (years.get(f.period_end) for f in (company.latest, company.previous))
        if new and old and old["value"]:
            return figure.metric, (new["value"] - old["value"]) / abs(old["value"])
    return None


def _describe(metric: str, change: float) -> str:
    name = KEY_FIGURES.get(metric, metric.replace("_", " ").capitalize())
    return f"{name} {'rose' if change > 0 else 'fell'} {abs(change):.0%} (SEC data)"


def label_change(now: Finding, before: Finding, facts: dict) -> YearChange:
    """Compare the same risk in two years: official figures first, then severity."""
    title = before.title
    if move := _official_move(now, facts):
        metric, change = move
        bad = change > MATERIAL if metric in RISE_IS_BAD else change < -MATERIAL
        return YearChange(
            label="worse" if bad else "unchanged",
            basis=_describe(metric, change),
            previous_title=title,
        )
    if LEVEL[now.severity] > LEVEL[before.severity]:
        basis = f"Severity went from {before.severity} to {now.severity}"
        return YearChange(label="worse", basis=basis, previous_title=title)
    return YearChange(label="unchanged", basis="Also a red flag last year", previous_title=title)


def compare(
    current: list[Finding], previous: list[Finding], cosines: list[list[float]], facts: dict
) -> list[Finding]:
    """Label every current finding. Returns last year's findings that have no match."""
    pairs = sorted(
        (
            (similarity(a, b, cosines[i][j]), i, j)
            for i, a in enumerate(current)
            for j, b in enumerate(previous)
            if a.topic == b.topic
        ),
        reverse=True,
    )
    used_now: set[int] = set()
    used_before: set[int] = set()
    for score, i, j in pairs:
        if score < MATCH_SCORE or i in used_now or j in used_before:
            continue
        used_now.add(i)
        used_before.add(j)
        current[i].change = label_change(current[i], previous[j], facts)
    for i, finding in enumerate(current):
        if i not in used_now:
            finding.change = YearChange(label="new", basis="Not a red flag in last year's report")
    return [f for j, f in enumerate(previous) if j not in used_before]


def why_gone(before: Finding, this_year: list[Evidence], facts: dict) -> str | None:
    """Is a risk from last year really gone? Returns the reason, or None if it is not.

    That no agent raised it this year proves nothing. Either the official figure got better, or
    this year's report no longer has a passage like it. When in doubt, it is not called gone.
    """
    if move := _official_move(before, facts):
        metric, change = move
        better = change < -MATERIAL if metric in RISE_IS_BAD else change > MATERIAL
        return _describe(metric, change) if better else None
    claim = words_of(before.statement) - COMMON - words_of(get_company(before.company).name)
    for new in map(words_of, (e.text for e in this_year)):
        if share(claim, new) >= SAME_CLAIM:
            return None
        if any(share(words_of(old.text), new) >= SAME_PASSAGE for old in before.evidence):
            return None
    return "This year's report has no passage like it"
