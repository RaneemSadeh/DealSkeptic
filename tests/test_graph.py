"""The deal team's wiring, with a scripted model in place of a real one."""

import json

import pytest

from dealskeptic import graph as graph_module
from dealskeptic.graph import DealTeam, merge_findings, name_pages
from dealskeptic.llm import LLMError
from dealskeptic.models import Draft, Evidence, Ruling, SearchPlan, Usage

TABLE = "Net cash provided by operating activities | 549.9 | 1,300.8"


class FakeTools:
    calls = 0

    async def search(self, company, question, limit=5, fiscal_year=None):
        self.calls += 1
        return [
            Evidence(
                id=f"{company}-{fiscal_year}-0001",
                section="Item 7. MD&A",
                fiscal_year=fiscal_year,
                source_url="https://www.sec.gov/",
                text=TABLE,
            )
        ]


def draft(amount: str, year: int = 2026) -> Draft:
    return Draft.model_validate(
        {
            "findings": [
                {
                    "title": "Operating cash flow fell",
                    "passages": ["P1"],
                    "severity": "high",
                    "statement": f"Operating cash flow fell to ${amount} million in fiscal {year}.",
                    "figures": [],
                    "question": "Why?",
                }
            ],
            "missing": [],
        }
    )


class ScriptedLLM:
    """Finds one risk under cash flow. `amounts` are what it claims on each try."""

    def __init__(self, amounts, verdict="confirmed", kind="specific", broken=(), last_year=None):
        self.amounts, self.verdict = list(amounts), verdict
        self.kind, self.broken, self.last_year = kind, broken, last_year
        self.usage, self.rulings, self.prompts = Usage(), 0, []

    async def ask(self, system, user, schema, careful=False):
        self.prompts.append(user)
        if schema in self.broken:
            raise LLMError("ran out of space")
        if schema is SearchPlan:
            return SearchPlan(questions=["operating cash flow", "improvement"])
        if schema is Ruling:
            self.rulings += 1
            agrees = {"confirmed": "yes", "rejected": "no", "unproven": "not_stated"}
            fact = {"claim_says": "a", "report_says": "b", "agrees": agrees[self.verdict]}
            return Ruling(
                facts=[fact],
                kind=self.kind,
                verdict=self.verdict,
                reason="Because.",
                passages=["P1"],
            )
        if "Topic: Cash flow" in user and "fiscal 2026" in user:
            return draft(self.amounts.pop(0)) if self.amounts else Draft(findings=[], missing=[])
        if "Topic: Cash flow" in user and self.last_year:
            return draft(self.last_year, 2025)
        return Draft(findings=[], missing=[])


@pytest.fixture(autouse=True)
def folders(monkeypatch, tmp_path, fake_models):
    monkeypatch.setattr(graph_module.get_settings(), "runs_dir", tmp_path)
    return tmp_path


async def test_good_finding_reaches_the_report(folders):
    events = []
    llm = ScriptedLLM(["549.9"])
    report = await DealTeam(llm, FakeTools(), lambda s, t: events.append(s)).review("SWKS")
    assert [f.verdict.label for f in report.findings] == ["confirmed"]
    assert report.findings[0].change.label == "new"
    assert {"finance", "risk", "check_numbers", "skeptic", "compare_years"} <= set(events)
    assert (folders / report.run_id / "report.md").exists()
    ledger = json.loads((folders / "ledger.jsonl").read_text().splitlines()[0])
    assert ledger["verdicts"][0]["label"] == "confirmed" and ledger["tool_calls"] > 0


async def test_wrong_figure_gets_one_more_try_and_can_recover():
    llm = ScriptedLLM(["349.9", "549.9"])
    report = await DealTeam(llm, FakeTools()).review("SWKS")
    assert len(report.findings) == 1 and report.findings[0].attempt == 2
    assert not report.rejected
    assert "349.9" in report.findings[0].first_version
    assert "not printed" in report.findings[0].first_rejection
    retry = next(p for p in llm.prompts if "An earlier finding on this topic was rejected" in p)
    assert "$349.9 million. This is not printed" in retry


async def test_second_rejection_drops_the_finding():
    llm = ScriptedLLM(["349.9", "249.9"])
    report = await DealTeam(llm, FakeTools()).review("SWKS")
    assert not report.findings
    assert len(report.rejected) == 1 and report.rejected[0].verdict.decided_by == "number_check"
    assert llm.rulings == 0  # code stopped both, so the skeptic was never paid to look


async def test_skeptic_can_reject():
    llm = ScriptedLLM(["549.9", "549.9"], verdict="rejected")
    report = await DealTeam(llm, FakeTools()).review("SWKS")
    assert not report.findings and report.rejected[0].verdict.decided_by == "skeptic"


async def test_unproven_findings_stay_in_the_report_and_say_so():
    report = await DealTeam(ScriptedLLM(["549.9"], "unproven"), FakeTools()).review("SWKS")
    assert report.findings[0].verdict.label == "unproven"


async def test_last_years_risk_is_gone_only_if_nobody_raised_it_this_year():
    raised = ScriptedLLM(["349.9", "249.9"], last_year="1,300.8")  # rejected twice this year
    assert not (await DealTeam(raised, FakeTools()).review("SWKS")).gone


async def test_last_years_risk_is_gone():
    class NewText(FakeTools):
        async def search(self, company, question, limit=5, fiscal_year=None):
            hits = await super().search(company, question, limit, fiscal_year)
            if fiscal_year == 2026:
                hits[0].text = "The board approved a new share buyback."
            return hits

    llm = ScriptedLLM([], last_year="1,300.8")
    report = await DealTeam(llm, NewText()).review("SWKS")
    assert [f.change.label for f in report.gone] == ["gone"]
    assert report.gone[0].verdict.label == "confirmed"


async def test_a_wrong_risk_from_last_year_is_not_called_gone():
    llm = ScriptedLLM([], verdict="rejected", last_year="1,300.8")
    team = DealTeam(llm, FakeTools())
    team.tools.search = FakeTools().search
    assert not (await team.review("SWKS")).gone


async def test_last_years_risk_is_not_gone_while_the_report_still_shows_it():
    llm = ScriptedLLM([], last_year="1,300.8")  # nobody raised it, but the passage is there
    assert not (await DealTeam(llm, FakeTools()).review("SWKS")).gone


async def test_good_news_is_dropped_without_a_second_try():
    llm = ScriptedLLM(["549.9"], kind="good_news")
    report = await DealTeam(llm, FakeTools()).review("SWKS")
    assert not report.findings
    assert report.rejected[0].verdict.routine and report.rejected[0].attempt == 1


async def test_a_general_warning_sinks_to_the_bottom():
    report = await DealTeam(ScriptedLLM(["549.9"], kind="general"), FakeTools()).review("SWKS")
    assert report.findings[0].severity == "low"


async def test_a_wrong_finding_is_called_wrong_even_if_it_is_good_news():
    llm = ScriptedLLM(["549.9", "549.9"], verdict="rejected", kind="good_news")
    report = await DealTeam(llm, FakeTools()).review("SWKS")
    assert not report.rejected[0].verdict.routine


@pytest.mark.parametrize("broken", [(Ruling,), (SearchPlan, Ruling)])
async def test_a_skeptic_without_an_answer_does_not_stop_the_review(broken):
    report = await DealTeam(ScriptedLLM(["549.9"], broken=broken), FakeTools()).review("SWKS")
    assert report.findings[0].verdict.label == "unproven"
    assert "no usable answer" in report.findings[0].verdict.reason


async def test_a_topic_without_an_answer_is_named_in_the_report(folders):
    report = await DealTeam(ScriptedLLM([], broken=(Draft,)), FakeTools()).review("SWKS")
    assert len(report.notes) == 11 and any("Cash flow" in n for n in report.notes)
    assert "Not covered" in (folders / report.run_id / "report.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("Both facts are stated in P1 and P2.", "Both facts are stated on page 4 and page 9."),
        ("The passage P1 states the exact figure.", "Page 4 states the exact figure."),
        ("P1 and P3 agree.", "Page 4 agree."),
        ("Passages P2 confirm it, and P7 too.", "Page 9 confirm it, and the report too."),
    ],
)
def test_reasons_name_pages_instead_of_labels(reason, expected):
    def evidence(page):
        return Evidence(id="x", section="s", fiscal_year=2026, source_url="u", text="t", page=page)

    shown = {"P1": evidence(4), "P2": evidence(9), "P3": evidence(4)}
    assert name_pages(reason, shown) == expected


def test_newer_version_replaces_older_one():
    class F:
        def __init__(self, id, attempt):
            self.id, self.attempt = id, attempt

    merged = merge_findings([F("a", 1), F("b", 1)], [F("a", 2)])
    assert [(f.id, f.attempt) for f in merged] == [("a", 2), ("b", 1)]


@pytest.mark.parametrize(
    ("answers", "verdict", "final"),
    [
        (["yes", "yes"], "confirmed", "confirmed"),
        (["yes", "no"], "confirmed", "rejected"),  # it saw a difference but confirmed anyway
        (["yes", "not_stated"], "confirmed", "unproven"),
        (["yes", "yes"], "rejected", "unproven"),  # no ground to reject
        (["yes", "not_stated"], "rejected", "rejected"),
    ],
)
def test_the_verdict_must_follow_from_the_facts(answers, verdict, final):
    facts = [{"claim_says": "a", "report_says": "b", "agrees": a} for a in answers]
    ruling = Ruling(facts=facts, kind="specific", verdict=verdict, reason="r", passages=[])
    assert DealTeam.final_label(ruling) == final


async def test_each_review_counts_only_its_own_searches():
    tools = FakeTools()
    first = await DealTeam(ScriptedLLM(["549.9"]), tools).review("SWKS")
    second = await DealTeam(ScriptedLLM(["549.9"]), tools).review("SWKS")
    # The second review reuses last year's saved findings, so it needs fewer searches.
    assert 0 < second.usage.tool_calls < first.usage.tool_calls


def test_a_claim_that_cites_the_wrong_passage_also_gets_the_right_one():
    def evidence(number, text):
        return Evidence(id=str(number), section="s", fiscal_year=2026, source_url="u", text=text)

    passages = [
        evidence(1, "Our bylaws could delay a change of control."),
        evidence(2, "Patent litigation could invalidate our proprietary rights."),
    ]
    item = draft("5").findings[0]
    item.statement = "Patent litigation could invalidate the proprietary rights of the company."
    topic = graph_module.TOPICS["legal"]
    finding = DealTeam._to_finding(item, "SWKS", 2026, topic, 1, passages, None)
    assert [e.id for e in finding.evidence] == ["1", "2"]
