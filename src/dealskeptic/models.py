"""The data that moves between the agents."""

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["high", "medium", "low"]
VerdictLabel = Literal["confirmed", "rejected", "unproven"]
Metric = Literal[
    "revenue",
    "gross_profit",
    "operating_income",
    "net_income",
    "operating_cash_flow",
    "capital_expenditure",
    "cash",
    "inventory",
    "receivables",
    "payables",
    "long_term_debt",
    "goodwill",
    "goodwill_impairment",
    "restructuring",
    "research_and_development",
    "stock_compensation",
    "interest_expense",
    "income_tax",
    "share_buybacks",
    "current_assets",
    "current_liabilities",
    "equity",
    "other",
]
Unit = Literal["dollars", "thousands", "millions", "billions", "percent"]


class Figure(BaseModel):
    metric: Metric
    value: float
    unit: Unit
    fiscal_year: int


class Evidence(BaseModel):
    id: str
    section: str
    heading: str = ""
    fiscal_year: int
    page: int | None = None
    source_url: str
    text: str


class NumberCheck(BaseModel):
    """What plain code found when it checked one figure."""

    claim: str
    status: Literal["match", "mismatch", "not_available"]
    source: Literal["sec", "passage"]
    detail: str
    sec_value: float | None = None
    sec_tag: str | None = None


class Verdict(BaseModel):
    label: VerdictLabel
    reason: str
    decided_by: Literal["skeptic", "number_check"] = "skeptic"
    routine: bool = False  # true, but good news, so not a red flag
    searches: list[str] = Field(default_factory=list)
    counter_evidence: list[Evidence] = Field(default_factory=list)


class YearChange(BaseModel):
    label: Literal["new", "worse", "unchanged", "gone"]
    basis: str
    previous_title: str | None = None


class Finding(BaseModel):
    id: str
    company: str
    fiscal_year: int
    agent: Literal["finance", "risk"]
    topic: str
    title: str
    statement: str
    severity: Severity
    evidence: list[Evidence] = Field(default_factory=list)
    figures: list[Figure] = Field(default_factory=list)
    question: str = ""
    checks: list[NumberCheck] = Field(default_factory=list)
    verdict: Verdict | None = None
    change: YearChange | None = None
    attempt: int = 1
    first_version: str = ""  # what it said before it was rejected and corrected
    first_rejection: str = ""


class KeyFigure(BaseModel):
    metric: str
    label: str
    current: float
    previous: float | None
    change_pct: float | None


class Usage(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    tool_calls: int = 0
    seconds: float = 0.0


class Report(BaseModel):
    run_id: str
    created_at: str
    company: str
    company_name: str
    fiscal_year: int
    previous_year: int | None
    model: str
    fingerprint: str = ""
    findings: list[Finding]
    rejected: list[Finding]
    gone: list[Finding]
    key_figures: list[KeyFigure]
    notes: list[str] = Field(default_factory=list)  # what the team could not read or check
    usage: Usage


# ---- What the language model must return ------------------------------------------------


class DraftFigure(BaseModel):
    metric: Metric = Field(description="Use 'other' when no listed metric fits exactly")
    value: float = Field(description="The number exactly as printed, without the unit")
    unit: Unit
    fiscal_year: int


class DraftFinding(BaseModel):
    # The model fills these in from top to bottom: first the facts, then what it makes of them.
    statement: str = Field(description="One or two sentences with the exact figures and years")
    passages: list[str] = Field(description="Labels of the passages that prove it, like P1")
    figures: list[DraftFigure] = Field(description="Company-wide figures used in the statement")
    title: str = Field(description="At most 10 plain words that sum up the statement")
    severity: Severity
    question: str = Field(description="One question to ask management")


class Draft(BaseModel):
    findings: list[DraftFinding] = Field(description="Zero, one or two findings")
    missing: list[str] = Field(description="Up to two search questions if evidence is missing")


class SearchPlan(BaseModel):
    questions: list[str] = Field(description="Two short search questions")


class FactCheck(BaseModel):
    claim_says: str
    report_says: str
    agrees: Literal["yes", "no", "not_stated"]


class Ruling(BaseModel):
    facts: list[FactCheck] = Field(description="One entry for every fact in the claim")
    kind: Literal["specific", "good_news", "general"] = Field(description="The type of claim")
    verdict: VerdictLabel
    reason: str = Field(description="One or two plain sentences for the deal team")
    passages: list[str] = Field(description="Labels of the passages that decided it")
