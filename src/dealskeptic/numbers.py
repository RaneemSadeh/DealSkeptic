"""The number check: plain code, no language model.

Two questions for every figure in a finding:
1. Is the figure really printed in the cited passages?
2. For standard company-wide figures: does it match what the company filed with the SEC,
   in amount, unit and period?
"""

import re
from itertools import combinations, permutations

from .companies import get_company
from .models import Figure, Finding, NumberCheck
from .reading import year_pairs
from .sec import METRIC_TAGS, load_facts

SCALE = {"dollars": 1, "thousands": 1e3, "millions": 1e6, "billions": 1e9}
# A figure that is off by one of these factors has the wrong unit, not a wrong amount.
UNIT_SLIPS = (1e-9, 1e-6, 1e-3, 1e3, 1e6, 1e9)

NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
AMOUNT = re.compile(rf"\$\s?({NUMBER})(?:\s*(thousand|million|billion))?", re.I)
WITH_UNIT = re.compile(rf"({NUMBER})(?:\s*(thousand|million|billion))?", re.I)
PERCENT = re.compile(rf"({NUMBER})\s*(?:%|percent\b)", re.I)
# "$549.9 million in fiscal 2026", "69% in 2024"
DATED = re.compile(
    rf"(\$?\s?({NUMBER})\s*(thousand|million|billion|%|percent)?)\s+in\s+(?:fiscal\s+)?(?:year\s+)?"
    r"(20\d\d)\b",
    re.I,
)

# Directions, such as "fell to $5 from $9", "rose from $5 to $9" and "91%, up from 89%".
UP = r"rose|risen|rising|increased|grew|climbed|jumped|up(?!\s+to\b)"
DOWN = r"fell|fallen|falling|decreased|declined|dropped|down"
MOVE = rf"\b(?P<move>{UP}|{DOWN})\b"


def _value(name: str) -> str:
    unit = r"thousand|million|billion|%|percent"
    return rf"(?P<{name}_money>\$)?\s?(?P<{name}>{NUMBER})\s?(?P<{name}_unit>{unit})?"


DATE = r"\d{1,2},\s20\d\d|20\d\d"
GAP = rf"(?:{DATE}|[^\d$%.;]){{0,60}}?"  # words and dates, but no other figure
SAME_CLAUSE = rf"(?:{DATE}|(?!\b(?:while|but|and|as|with)\b)[^\d$%.;]){{0,60}}?"
FROM = r"\s(?:from|compared\s(?:to|with))\s"
SIZE = rf"(?:\s(?:by\s)?(?:approximately\s)?\$?(?:{NUMBER})\s?(?:%|percent|million|billion)?,?)?"
DIRECTIONS = (
    re.compile(rf"{MOVE}{SIZE}{GAP}\sto\s{_value('now')}{GAP}{FROM}{_value('before')}", re.I),
    re.compile(rf"{MOVE}{SIZE}{GAP}\sfrom\s{_value('before')}{GAP}\sto\s{_value('now')}", re.I),
    re.compile(rf"{_value('now')}{SAME_CLAUSE}{MOVE}\sfrom\s{_value('before')}", re.I),
)


def _to_float(text: str) -> float:
    return float(text.replace(",", ""))


def _tolerance(printed: str) -> float:
    """Half of the last printed digit: 38.4 may stand for 38.35 to 38.45."""
    decimals = len(printed.split(".")[1]) if "." in printed else 0
    return 0.5 * 10**-decimals * 1.001


def _format(value: float) -> str:
    sign = "-" if value < 0 else ""
    value = abs(value)
    if value >= 1e10:
        return f"{sign}${value / 1e9:,.2f} billion"
    if value >= 1e6:
        return f"{sign}${value / 1e6:,.1f} million"
    return f"{sign}${value:,.0f}"


def readable_amounts(text: str) -> str:
    """ "$354,230 thousand" becomes "$354.2 million". For the reader, after all checks."""

    def rewrite(match: re.Match) -> str:
        value = _to_float(match.group(1))
        return f"${value / 1000:,.1f} million" if value >= 1000 else match.group(0)

    return re.sub(rf"\$\s?({NUMBER})\s+thousand\b", rewrite, text)


def printed_amounts(finding: Finding) -> list[float]:
    """Every amount in the cited passages, in dollars.

    A table prints 382 and says "in thousands" somewhere else, so the unit comes from the company
    list. In running text the unit can stand far away ("$5.0, $6.0 and $7.0 million"), so there
    every unit is allowed.
    """
    table_scale = SCALE[get_company(finding.company).table_unit]
    amounts = []
    for evidence in finding.evidence:
        lower = evidence.text.lower()
        scales = {table_scale} | {SCALE[u] for u in SCALE if f"in {u}" in lower}
        for line in evidence.text.split("\n"):
            for number, word in WITH_UNIT.findall(line):
                value = _to_float(number)
                if word:
                    amounts.append(value * SCALE[f"{word.lower()}s"])
                elif " | " in line:
                    amounts += [value * scale for scale in scales]
                    if value < 1000:  # for example dollars per share
                        amounts.append(value)
                else:
                    amounts += [value * scale for scale in SCALE.values()]
    return amounts


def _stated_amounts(statement: str) -> list[tuple[str, float, float]]:
    """Each amount in a claim: its text, its value in dollars, and how far rounding may go."""
    result = []
    for match in AMOUNT.finditer(statement):
        printed, word = match.group(1), (match.group(2) or "").lower()
        scale = SCALE.get(f"{word}s", 1)
        result.append(
            (match.group(0).strip(), _to_float(printed) * scale, _tolerance(printed) * scale)
        )
    return result


def check_in_passages(finding: Finding) -> list[NumberCheck]:
    """Look for every amount and percentage of the statement in the cited passages."""
    text = "\n".join(e.text for e in finding.evidence)
    numbers = [_to_float(n) for n in re.findall(NUMBER, text)]
    amounts = printed_amounts(finding)
    stated = _stated_amounts(finding.statement)
    # Figures that are printed. Differences and growth rates may be worked out from these.
    base = [v for _, v, slack in stated if any(abs(a - v) <= slack for a in amounts)]
    checks = []

    def record(claim: str, found: bool, worked_out: bool) -> None:
        detail = (
            "Printed in the cited passages"
            if found
            else "Correctly worked out from two printed figures"
            if worked_out
            else "Not printed in the cited passages"
        )
        status = "match" if found or worked_out else "mismatch"
        checks.append(NumberCheck(claim=claim, status=status, source="passage", detail=detail))

    seen = set()
    for claim, target, slack in stated:
        if claim in seen:
            continue
        seen.add(claim)
        found = any(abs(a - target) <= slack for a in amounts)
        worked_out = any(abs(abs(a - b) - target) <= 3 * slack for a, b in combinations(base, 2))
        record(claim, found, worked_out)
    for match in PERCENT.finditer(finding.statement):
        claim = match.group(0).strip()
        if claim in seen:
            continue
        seen.add(claim)
        target, slack = _to_float(match.group(1)), _tolerance(match.group(1))
        found = any(abs(n - target) <= slack for n in numbers)
        worked_out = any(
            abs(rate * 100 - target) <= 1.5 * slack
            for a, b in permutations(base, 2)
            if b
            for rate in (abs(a - b) / b, a / b)  # a growth rate, or a share of a total
        )
        record(claim, found, worked_out)
    return checks


def check_years(finding: Finding) -> list[NumberCheck]:
    """Is each figure given for the right year? Uses table columns and 'respectively' lists.

    Only a clear case counts: the figure must be printed in the evidence, always next to a
    year that code can read, and never next to the year in the claim.
    """
    text = "\n".join(e.text for e in finding.evidence)
    pairs = year_pairs(text)
    printed = [_to_float(n) for n in re.findall(NUMBER, text)]
    checks = []
    for match in DATED.finditer(finding.statement):
        claim, number, word, year = match.groups()
        word = (word or "").lower()
        money = "$" in claim or word in {"thousand", "million", "billion"}
        scale = SCALE.get(f"{word}s", 1)
        target, slack = _to_float(number) * scale, _tolerance(number) * scale
        scales = tuple(SCALE.values()) if money else (1,)

        def same(n: float, target=target, slack=slack, scales=scales) -> bool:
            return any(abs(n * s - target) <= slack for s in scales)

        years = [y for n, y in pairs if same(n)]
        if not years or int(year) in years or sum(map(same, printed)) > len(years):
            continue
        found = " and ".join(str(y) for y in sorted(set(years), reverse=True))
        checks.append(
            NumberCheck(
                claim=match.group(0).strip(),
                status="mismatch",
                source="passage",
                detail=f"Wrong year: the report gives this figure for fiscal {found}",
            )
        )
    return checks


def check_directions(finding: Finding) -> list[NumberCheck]:
    """Does "up" really mean up? Compares the two figures inside the claim itself."""
    checks = []
    for match in (m for pattern in DIRECTIONS for m in pattern.finditer(finding.statement)):
        part = match.groupdict()
        units = [(part[f"{k}_unit"] or "").lower().replace("percent", "%") for k in _KINDS]
        money = [bool(part[f"{k}_money"]) for k in _KINDS]
        if money[0] != money[1] or not (money[0] or units == ["%", "%"]):
            continue  # not the same kind of figure
        if money[0] and "" in units:  # "from $754.7 to $1,070.0 million"
            units = [units[0] or units[1]] * 2
        now, before = (
            _to_float(part[k]) * SCALE.get(f"{unit}s", 1)
            for k, unit in zip(_KINDS, units, strict=True)
        )
        claimed_up = re.fullmatch(UP, part["move"], re.I) is not None
        if now == before or claimed_up == (now > before):
            continue
        checks.append(
            NumberCheck(
                claim=match.group(0).strip(),
                status="mismatch",
                source="passage",
                detail=f"Wrong direction: this is a {'rise' if now > before else 'fall'}",
            )
        )
    return checks


_KINDS = ("now", "before")


def check_with_sec(figure: Figure, ticker: str, facts: dict | None = None) -> NumberCheck:
    """Compare one figure with the company's own SEC data: amount, unit and period."""
    name = figure.metric.replace("_", " ")
    claim = f"{name} {figure.value:g} {figure.unit}, fiscal {figure.fiscal_year}"
    company = get_company(ticker)
    end = company.period_end(figure.fiscal_year)
    metrics = (facts or load_facts(ticker))["metrics"]
    if figure.metric not in METRIC_TAGS or figure.unit == "percent" or not end:
        return NumberCheck(
            claim=claim,
            status="not_available",
            source="sec",
            detail="Not a standard company-wide figure",
        )
    years = metrics.get(figure.metric, {})
    official = years.get(end)
    if not official:
        return NumberCheck(
            claim=claim,
            status="not_available",
            source="sec",
            detail="The company did not file this figure as standard data",
        )

    claimed = figure.value * SCALE[figure.unit]
    digits = f"{figure.value:.6f}".rstrip("0").rstrip(".")
    slack = _tolerance(digits) * SCALE[figure.unit]

    def same(a: float, b: float) -> bool:
        # A loss may be written as a positive number, so compare sizes.
        return abs(abs(a) - abs(b)) <= max(slack, 0.0005 * abs(b))

    value = official["value"]
    common = {
        "claim": claim,
        "source": "sec",
        "sec_value": value,
        "sec_tag": official["tag"],
    }
    if same(claimed, value):
        return NumberCheck(status="match", detail=f"SEC data: {_format(value)}", **common)
    for filing in company.filings:
        other = years.get(filing.period_end)
        if other and filing.period_end != end and other["value"] and same(claimed, other["value"]):
            detail = (
                f"Wrong period: this is the fiscal {filing.fiscal_year} figure. "
                f"Fiscal {figure.fiscal_year} was {_format(value)}"
            )
            return NumberCheck(status="mismatch", detail=detail, **common)
    for slip in UNIT_SLIPS:
        if value and abs(abs(claimed * slip) - abs(value)) <= 0.005 * abs(value):
            detail = f"Wrong unit: SEC data shows {_format(value)}"
            return NumberCheck(status="mismatch", detail=detail, **common)
    detail = f"Wrong amount: SEC data shows {_format(value)}"
    return NumberCheck(status="mismatch", detail=detail, **common)


def _printed_in(finding: Finding, figure: Figure) -> bool:
    target = abs(figure.value * SCALE[figure.unit])
    return any(abs(a - target) <= 0.0005 * target for a in printed_amounts(finding))


def check_finding(finding: Finding) -> list[NumberCheck]:
    sec = []
    stated = _stated_amounts(finding.statement)
    for figure in finding.figures:
        if figure.metric == "other":
            continue
        amount = figure.value * SCALE.get(figure.unit, 0)
        if not any(abs(abs(amount) - v) <= max(slack, 0.0005 * v) for _, v, slack in stated):
            continue  # the model filled in a figure that is not in its own claim
        check = check_with_sec(figure, finding.company)
        # A different amount that is printed in the filing is usually one segment or one part
        # of the total. That is not an error, so do not let code reject it.
        if check.detail.startswith("Wrong amount") and _printed_in(finding, figure):
            check.status = "not_available"
            check.detail = (
                f"Printed in the filing, but not the company-wide total "
                f"({_format(check.sec_value or 0)}). Probably a part of it"
            )
        sec.append(check)
    return sec + check_in_passages(finding) + check_years(finding) + check_directions(finding)


def sec_errors(finding: Finding) -> list[NumberCheck]:
    return [c for c in finding.checks if c.source == "sec" and c.status == "mismatch"]
