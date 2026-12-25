"""Reading aids: plain code that spells out what small models often misread.

Filings love sentences such as "During fiscal 2026, 2025 and 2024, X was 61%, 67% and 69%,
respectively". A model can easily pair 61% with 2024. Code pairs them correctly every time.
"""

import re

PERIOD = r"(?:fiscal\s+(?:years?\s+)?)?(?:\w+\s+\d{1,2},\s+)?(20\d\d)"
SEPARATOR = r"(?:\s*,\s*(?:and\s+)?|\s+and\s+)"
PERIODS = re.compile(
    rf"{PERIOD}(?:\s*\([^)]*\))?(?:{SEPARATOR}{PERIOD}(?:\s*\([^)]*\))?){{1,2}}", re.I
)
VALUE = r"\$?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*(?:%|percent|million|billion))?"
VALUES = re.compile(rf"{VALUE}(?:{SEPARATOR}{VALUE}){{1,2}}", re.I)
UNIT = re.compile(r"(%|percent|million|billion)\s*$", re.I)


def _is_year(text: str) -> bool:
    return bool(re.fullmatch(r"(?:19|20)\d\d", text.strip()))


def pair_respectively(text: str) -> list[str]:
    """Return one line for each 'A, B and C ... respectively' pattern that is clear."""
    notes = []
    for sentence in re.split(r"(?<=[a-z)%])\.\s+(?=[A-Z])", text):
        if "respectively" not in sentence.lower():
            continue
        found = PERIODS.search(sentence)
        years = re.findall(r"20\d\d", found.group(0)) if found else []
        if len(years) < 2:
            continue
        rest = sentence[: found.start()] + " ; " + sentence[found.end() :]
        for match in VALUES.finditer(rest):
            values = [v.strip() for v in re.findall(VALUE, match.group(0), flags=re.I)]
            if len(values) != len(years) or any(_is_year(v) for v in values):
                continue
            unit = UNIT.search(values[-1])  # "61, 67 and 69 percent": the unit comes last
            if unit and not any(UNIT.search(v) for v in values[:-1]):
                values = [f"{v} {unit.group(1)}" for v in values[:-1]] + values[-1:]
            pairs = "; ".join(f"fiscal {y} = {v}" for y, v in zip(years, values, strict=True))
            notes.append(pairs)
    return list(dict.fromkeys(notes))


def with_reading_aid(text: str) -> str:
    notes = pair_respectively(text)
    if not notes:
        return text
    return text + "\n[Reading aid added by code: " + " | ".join(notes) + "]"


# ---- Which year does a figure belong to? -------------------------------------------------

CELL_YEAR = re.compile(r"\b(20\d\d)\b")
NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")


def _number(text: str) -> float | None:
    found = NUMBER.search(text)
    return float(found.group(0).replace(",", "")) if found else None


def table_pairs(text: str) -> list[tuple[float, int]]:
    """Pair every table cell with the year at the top of its column."""
    pairs: list[tuple[float, int]] = []
    header: list[int | None] = []
    for line in text.split("\n"):
        cells = line.split(" | ")
        years = [int(m.group(1)) if (m := CELL_YEAR.search(c)) else None for c in cells]
        if sum(y is not None for y in years) >= 2:
            # The first header cell is often a label such as "(in millions)".
            header = years if years[0] is not None else years[1:]
            continue
        values = cells[1:]
        if not header or len(values) != len(header):
            continue
        for cell, year in zip(values, header, strict=True):
            number = _number(cell)
            if year and number is not None:
                pairs.append((number, year))
    return pairs


def year_pairs(text: str) -> list[tuple[float, int]]:
    """Every (number, fiscal year) pair that code can read without doubt."""
    pairs = table_pairs(text)
    for note in pair_respectively(text):
        for part in note.split("; "):
            left, right = part.split(" = ")
            number = _number(right)
            if number is not None:
                pairs.append((number, int(left.split()[-1])))
    return pairs
