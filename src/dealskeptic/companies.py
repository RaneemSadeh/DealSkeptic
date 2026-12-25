"""The list of companies and annual reports that DealSkeptic can review."""

import json
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel

from .config import get_settings


class Filing(BaseModel):
    fiscal_year: int
    period_end: str
    filed: str
    file: str
    url: str


class Company(BaseModel):
    ticker: str
    name: str
    cik: str
    role: str
    table_unit: Literal["dollars", "thousands", "millions"]  # the unit of the main tables
    filings: list[Filing]

    @property
    def latest(self) -> Filing:
        return max(self.filings, key=lambda f: f.fiscal_year)

    @property
    def previous(self) -> Filing | None:
        older = sorted(self.filings, key=lambda f: f.fiscal_year)[:-1]
        return older[-1] if older else None

    def period_end(self, fiscal_year: int) -> str | None:
        return next((f.period_end for f in self.filings if f.fiscal_year == fiscal_year), None)


@lru_cache
def load_companies() -> dict[str, Company]:
    raw = json.loads((get_settings().data_dir / "companies.json").read_text(encoding="utf-8"))
    return {c["ticker"]: Company(**c) for c in raw["companies"]}


def get_company(ticker: str) -> Company:
    companies = load_companies()
    if ticker.upper() not in companies:
        raise KeyError(f"Unknown company {ticker!r}. Choose one of: {', '.join(companies)}")
    return companies[ticker.upper()]
