"""Get annual reports and official figures from the SEC."""

import json
import time

import httpx

from .companies import Company, load_companies
from .config import get_settings
from .filings import find_file

# Our metric names, and the XBRL tags companies use for them (first match wins).
METRIC_TAGS: dict[str, list[str]] = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capital_expenditure": ["PaymentsToAcquirePropertyPlantAndEquipment"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "inventory": ["InventoryNet"],
    "receivables": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"],
    "payables": ["AccountsPayableCurrent"],
    "long_term_debt": ["LongTermDebt", "LongTermDebtNoncurrent"],
    "goodwill": ["Goodwill"],
    "goodwill_impairment": ["GoodwillImpairmentLoss"],
    "restructuring": ["RestructuringCharges"],
    "research_and_development": ["ResearchAndDevelopmentExpense"],
    "stock_compensation": ["ShareBasedCompensation"],
    "interest_expense": ["InterestExpense"],
    "income_tax": ["IncomeTaxExpenseBenefit"],
    "share_buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "equity": ["StockholdersEquity"],
}


class SecBlocked(RuntimeError):
    """The SEC refused the request."""


def _get(url: str) -> bytes:
    agent = get_settings().sec_user_agent
    if not agent:
        raise SecBlocked("Set SEC_USER_AGENT in .env, for example: 'My project me@example.com'")
    time.sleep(0.2)  # stay far below the SEC limit of 10 requests per second
    response = httpx.get(url, headers={"User-Agent": agent}, timeout=60, follow_redirects=True)
    if response.status_code == 403:
        raise SecBlocked(f"The SEC refused {url}")
    response.raise_for_status()
    return response.content


def fetch_filings() -> list[str]:
    """Download any missing report. Returns the steps left for a person, if any."""
    folder = get_settings().data_dir / "filings"
    folder.mkdir(parents=True, exist_ok=True)
    todo = []
    for company in load_companies().values():
        for filing in company.filings:
            if find_file(folder, filing.file):
                continue
            try:
                (folder / f"{filing.file}.htm").write_bytes(_get(filing.url))
            except (SecBlocked, httpx.HTTPError) as error:
                todo.append(f"{error}\n  Open {filing.url} and save it in {folder}")
    return todo


def annual_facts(raw: dict, period_ends: set[str]) -> dict[str, dict[str, dict]]:
    """Keep full-year (or year-end) values for the fiscal years we know about.

    The API returns quarters, restatements and other forms too. Only 10-K values that end
    on a known fiscal year end count, and flows must span about a year.
    """
    from datetime import date

    facts = raw["facts"]["us-gaap"]
    result: dict[str, dict[str, dict]] = {}
    for metric, tags in METRIC_TAGS.items():
        for tag in tags:
            for row in facts.get(tag, {}).get("units", {}).get("USD", []):
                if row["form"] not in {"10-K", "10-K/A"} or row["end"] not in period_ends:
                    continue
                if "start" in row:
                    days = (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days
                    if not 350 <= days <= 380:
                        continue
                kept = result.setdefault(metric, {}).get(row["end"])
                # A later filing may restate a figure: keep the latest one.
                if kept is None or (kept["tag"] == tag and row["filed"] >= kept["filed"]):
                    result[metric][row["end"]] = {
                        "value": row["val"],
                        "unit": "USD",
                        "tag": tag,
                        "filed": row["filed"],
                        "accession": row["accn"],
                    }
    return {metric: years for metric, years in result.items() if years}


def fetch_facts(company: Company) -> dict:
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{company.cik}.json"
    ends = {f.period_end for f in company.filings}
    data = {
        "ticker": company.ticker,
        "source": url,
        "metrics": annual_facts(json.loads(_get(url)), ends),
    }
    path = get_settings().data_dir / "facts" / f"{company.ticker}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return data


def load_facts(ticker: str) -> dict:
    path = get_settings().data_dir / "facts" / f"{ticker}.json"
    return json.loads(path.read_text(encoding="utf-8"))
