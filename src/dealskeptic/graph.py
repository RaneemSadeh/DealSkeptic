"""The deal team: two specialists, a number check and a skeptic, wired with LangGraph."""

import asyncio
import operator
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, TypedDict

import numpy as np
from langgraph.graph import END, START, StateGraph

from .companies import get_company
from .compare import COMMON, compare, key_figures, share, why_gone, words_of
from .config import get_settings
from .llm import LLM, LLMError
from .models import (
    Draft,
    DraftFinding,
    Evidence,
    Figure,
    Finding,
    Report,
    Ruling,
    SearchPlan,
    Verdict,
    VerdictLabel,
    YearChange,
)
from .numbers import check_finding, check_in_passages, readable_amounts, sec_errors
from .padding import kind_of_claim, same_claim
from .prompts import (
    PLAN_SYSTEM,
    PLAN_USER,
    TOPICS,
    Topic,
    fingerprint,
    skeptic_messages,
    specialist_messages,
)
from .sec import load_facts
from .tools import DocumentTools

MAX_ATTEMPTS = 2
HITS_PER_SEARCH = 4
MAX_PASSAGES = 9
WELL_CITED = 0.6  # share of a claim's words that its cited passages should contain
RANK = {"high": 0, "medium": 1, "low": 2}
CERTAINTY = {"confirmed": 0, "unproven": 1}


def merge_findings(old: list[Finding], new: list[Finding]) -> list[Finding]:
    """Both agents write to one list. A newer version of a finding replaces the older one."""
    merged = {f.id: f for f in old}
    merged.update({f.id: f for f in new})
    return list(merged.values())


class State(TypedDict):
    company: str
    fiscal_year: int
    attempts: int
    findings: Annotated[list[Finding], merge_findings]
    notes: Annotated[list[str], operator.add]
    report: Report | None


def _dedupe(groups: list[list[Evidence]], limit: int) -> list[Evidence]:
    """Take the best hit of every search first, then the second best, and so on."""
    seen: dict[str, Evidence] = {}
    for rank in range(max((len(g) for g in groups), default=0)):
        for group in groups:
            if rank < len(group):
                seen.setdefault(group[rank].id, group[rank])
    return list(seen.values())[:limit]


def name_pages(text: str, shown: dict[str, Evidence]) -> str:
    """The skeptic sees passages as P1, P2 and so on. A reader needs page numbers."""

    def page(match: re.Match) -> str:
        passage = shown.get(match.group(1))
        return f"page {passage.page}" if passage and passage.page else "the report"

    text = re.sub(r"\b(?:the\s+)?passages?\s+(?=P\d)", "", text, flags=re.I)
    text = re.sub(r"\b(P\d+)\b", page, text)
    text = re.sub(r"\bin (?=page \d)", "on ", text)
    text = re.sub(r"\b(page \d+)(,? and|,) \1\b", r"\1", text)  # two passages on one page
    return text[:1].upper() + text[1:]


class DealTeam:
    def __init__(
        self,
        llm: LLM,
        tools: DocumentTools,
        on_event: Callable[[str, str], None] = lambda stage, text: None,
    ):
        self.llm = llm
        self.tools = tools
        self.calls_before = tools.calls  # the tools may be shared with earlier reviews
        self.event = on_event

    # ---- Specialists -------------------------------------------------------------------

    async def _search(self, company: str, questions, year: int | None, limit: int) -> list:
        return await asyncio.gather(
            *(self.tools.search(company, q, limit, year) for q in questions)
        )

    async def study(
        self, company: str, year: int, topic: Topic, retry: Finding | None = None
    ) -> list[Finding]:
        """One specialist reads one topic. It may ask for one more search before it answers."""
        about = get_company(company)
        groups = await self._search(company, topic.searches, year, HITS_PER_SEARCH)
        passages = _dedupe(groups, MAX_PASSAGES)
        if retry:
            passages = _dedupe([retry.evidence, retry.verdict.counter_evidence, passages], 9)
        draft = await self.llm.ask(*specialist_messages(topic, about, year, passages, retry), Draft)
        questions = [q for q in draft.missing if q.strip()][:2]
        if questions and not retry:
            extra = _dedupe(await self._search(company, questions, year, HITS_PER_SEARCH), 6)
            new = [p for p in extra if p.id not in {q.id for q in passages}][:4]
            if new:
                self.event("search", f"{topic.label}: looking again for “{questions[0]}”")
                passages = passages[: MAX_PASSAGES - len(new)] + new
                draft = await self.llm.ask(
                    *specialist_messages(topic, about, year, passages, None), Draft
                )
        found: list[Finding] = []
        for number, item in enumerate(draft.findings[: 1 if retry else 2], 1):
            finding = self._to_finding(item, company, year, topic, number, passages, retry)
            if finding and not any(same_claim(finding.statement, f.statement) for f in found):
                found.append(finding)
        return found

    @staticmethod
    def _to_finding(
        draft: DraftFinding,
        company: str,
        year: int,
        topic: Topic,
        number: int,
        passages: list[Evidence],
        retry: Finding | None,
    ) -> Finding | None:
        by_label = {f"P{i}": p for i, p in enumerate(passages, 1)}
        labels = [label.strip("[]() ").upper() for label in draft.passages]
        cited = list(dict.fromkeys(label for label in labels if label in by_label))
        finding = Finding(
            id=retry.id if retry else f"{company}-{year}-{topic.key}-{number}",
            company=company,
            fiscal_year=year,
            agent=topic.agent,
            topic=topic.key,
            title=draft.title.strip().rstrip("."),
            statement=draft.statement.strip(),
            severity=draft.severity,
            question=draft.question.strip(),
            evidence=[by_label[label] for label in cited],
            figures=[Figure(**f.model_dump()) for f in draft.figures],
            attempt=retry.attempt + 1 if retry else 1,
            first_version=retry.statement if retry else "",
            first_rejection=retry.verdict.reason if retry else "",
        )
        # The model sometimes cites the neighbour of the right passage. If a figure is not in
        # the cited passages but is in another passage it read, add that one.
        for passage in passages:
            missing = [c for c in check_in_passages(finding) if c.status == "mismatch"]
            if finding.evidence and not missing:
                break
            if passage in finding.evidence:
                continue
            trial = finding.model_copy(update={"evidence": [*finding.evidence, passage]})
            still = [c for c in check_in_passages(trial) if c.status == "mismatch"]
            if len(still) < len(missing):
                finding = trial
        # The same for words: if the cited text hardly mentions what the claim is about, add the
        # passage that does.
        if not finding.evidence:
            return None
        claim = words_of(finding.statement) - COMMON
        cited = words_of(" ".join(e.text for e in finding.evidence))
        best = max(passages, key=lambda p: share(claim, words_of(p.text)))
        weak = share(claim, cited) < WELL_CITED
        if weak and share(claim, words_of(best.text)) >= share(claim, cited) + 0.15:
            finding = finding.model_copy(update={"evidence": [*finding.evidence, best]})
        return finding

    async def _specialist(self, agent: str, state: State) -> dict:
        company, year = state["company"], state["fiscal_year"]
        if state["attempts"] == 0:
            jobs = [(t, None) for t in TOPICS.values() if t.agent == agent]
        else:
            jobs = [
                (TOPICS[f.topic], f)
                for f in state["findings"]
                if f.agent == agent and self.can_retry(f)
            ]
        notes = []

        async def run(topic: Topic, retry: Finding | None) -> list[Finding]:
            what = "correcting a rejected finding" if retry else f"reading fiscal {year}"
            self.event(agent, f"{topic.label}: {what}")
            try:
                found = await self.study(company, year, topic, retry)
            except LLMError:
                if not retry:  # a failed correction just leaves the finding rejected
                    notes.append(f"{topic.label}: the model gave no usable answer. Read this part")
                self.event(agent, f"{topic.label}: no usable answer")
                return []
            self.event(agent, f"{topic.label}: {len(found)} finding{'s' * (len(found) != 1)}")
            return found

        results = await asyncio.gather(*(run(t, f) for t, f in jobs))
        return {"findings": [f for group in results for f in group], "notes": notes}

    async def finance(self, state: State) -> dict:
        return await self._specialist("finance", state)

    async def risk(self, state: State) -> dict:
        return await self._specialist("risk", state)

    # ---- Number check: plain code -------------------------------------------------------

    @staticmethod
    def rule_by_numbers(finding: Finding) -> Finding:
        """Check every figure. Code rejects a finding when a figure is wrong or not printed."""
        finding = finding.model_copy(update={"checks": check_finding(finding)})
        wrong = sec_errors(finding)
        absent = [c for c in finding.checks if c.source == "passage" and c.status == "mismatch"]
        if wrong:
            reason = f"{wrong[0].claim}. {wrong[0].detail}."
        elif absent:
            detail = absent[0].detail
            if not detail.startswith("Wrong"):
                detail = "This is not printed in the cited passages"
            reason = f"{absent[0].claim}. {detail}."
        else:
            return finding
        finding.verdict = Verdict(label="rejected", reason=reason, decided_by="number_check")
        return finding

    async def check_numbers(self, state: State) -> dict:
        checked = [self.rule_by_numbers(f) for f in state["findings"] if not f.verdict]
        stopped = sum(1 for f in checked if f.verdict)
        self.event("check_numbers", f"Checked {len(checked)} findings, stopped {stopped}")
        return {"findings": checked}

    # ---- Skeptic -----------------------------------------------------------------------

    @staticmethod
    def final_label(ruling: Ruling) -> VerdictLabel:
        """The verdict must follow from the facts the skeptic listed, so code has the last word."""
        answers = {fact.agrees for fact in ruling.facts}
        if "no" in answers:
            return "rejected"
        if ruling.verdict == "confirmed" and "not_stated" in answers:
            return "unproven"
        if ruling.verdict == "rejected" and answers == {"yes"}:
            return "unproven"  # it agrees with every fact, so it has no ground to reject
        return ruling.verdict

    @staticmethod
    def _not_checked(searches: list[str]) -> Verdict:
        reason = "The skeptic gave no usable answer on this one. Check it against the report."
        return Verdict(label="unproven", reason=reason, searches=searches)

    async def challenge(self, finding: Finding) -> Finding:
        """Search for evidence against one finding, then rule on it."""
        about = get_company(finding.company)
        claim = PLAN_USER.format(
            company=about.name, fiscal_year=finding.fiscal_year, statement=finding.statement
        )
        try:
            plan = await self.llm.ask(PLAN_SYSTEM, claim, SearchPlan)
        except LLMError:
            plan = SearchPlan(questions=[])
        questions = [q for q in plan.questions if q.strip()][:2] or [finding.statement]
        cited = {e.id for e in finding.evidence}
        groups = await self._search(finding.company, questions, finding.fiscal_year, 4)
        counter = [p for p in _dedupe(groups, 8) if p.id not in cited][:4]
        try:
            ruling = await self.llm.ask(
                *skeptic_messages(about, finding, finding.evidence, counter), Ruling, careful=True
            )
        except LLMError:
            return finding.model_copy(update={"verdict": self._not_checked(questions)})
        shown = {f"P{i}": p for i, p in enumerate([*finding.evidence, *counter], 1)}
        used = [shown[x] for x in (p.strip("[]() ").upper() for p in ruling.passages) if x in shown]
        label = self.final_label(ruling)
        kind = kind_of_claim(finding.statement, finding.title) or ruling.kind
        routine = kind == "good_news" and label != "rejected"
        verdict = Verdict(
            label="rejected" if routine else label,
            reason=name_pages(ruling.reason, shown),
            routine=routine,
            searches=questions,
            counter_evidence=[p for p in used if p.id not in cited],
        )
        severity = "low" if kind == "general" else finding.severity
        return finding.model_copy(update={"verdict": verdict, "severity": severity})

    async def skeptic(self, state: State) -> dict:
        async def run(finding: Finding) -> Finding:
            self.event("skeptic", f"Trying to disprove: {finding.title}")
            ruled = await self.challenge(finding)
            self.event("skeptic", f"{ruled.verdict.label.capitalize()}: {finding.title}")
            return ruled

        ruled = await asyncio.gather(*(run(f) for f in state["findings"] if not f.verdict))
        return {"findings": list(ruled), "attempts": state["attempts"] + 1}

    @staticmethod
    def can_retry(finding: Finding) -> bool:
        """A wrong finding may be corrected. One that is true but routine has nothing to correct."""
        v = finding.verdict
        return v is not None and v.label == "rejected" and not v.routine

    @classmethod
    def route(cls, state: State) -> list[str]:
        """Wrong findings go back to the specialists once. After that they are dropped."""
        wrong = any(cls.can_retry(f) for f in state["findings"])
        if wrong and state["attempts"] < MAX_ATTEMPTS:
            return ["finance", "risk"]
        return ["compare_years"]

    # ---- Year on year and report --------------------------------------------------------

    async def baseline(self, company: str, year: int) -> list[Finding]:
        """Last year's findings, checked by code only and saved so they are made once."""
        settings = get_settings()
        path = (
            settings.runs_dir
            / "baseline"
            / f"{company}-{year}-{fingerprint(settings.model_name)}.jsonl"
        )
        if path.exists():
            lines = path.read_text(encoding="utf-8").splitlines()
            return [Finding.model_validate_json(line) for line in lines]
        self.event("compare_years", f"Reading fiscal {year} to compare")

        async def read(topic: Topic) -> list[Finding]:
            try:
                return await self.study(company, year, topic)
            except LLMError:
                return []

        groups = await asyncio.gather(*(read(t) for t in TOPICS.values()))
        checked = [self.rule_by_numbers(f) for group in groups for f in group]
        findings = [f for f in checked if not f.verdict]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f.model_dump_json() + "\n" for f in findings), encoding="utf-8")
        return findings

    async def compare_years(self, state: State) -> dict:
        company = get_company(state["company"])
        kept: list[Finding] = []
        for f in state["findings"]:
            # A corrected finding can end up saying the same as another one.
            twin = any(same_claim(f.statement, k.statement) for k in kept)
            if f.verdict and f.verdict.label != "rejected" and not twin:
                kept.append(f)
        gone: list[Finding] = []
        if company.previous and state["fiscal_year"] == company.latest.fiscal_year:
            before = await self.baseline(company.ticker, company.previous.fiscal_year)
            facts = load_facts(company.ticker)
            gone = compare(kept, before, self._cosines(kept, before), facts)
            # A risk that was raised this year and then rejected is not "gone".
            raised = [f.model_copy() for f in state["findings"] if f.verdict.label == "rejected"]
            gone = compare(raised, gone, self._cosines(raised, gone), facts)
            gone = await self._really_gone(gone, state["fiscal_year"], facts)
        counts = {
            label: sum(f.change is not None and f.change.label == label for f in kept)
            for label in ("new", "worse", "unchanged")
        }
        self.event(
            "compare_years",
            ", ".join(f"{n} {label}" for label, n in counts.items()) + f", {len(gone)} gone",
        )
        return {"findings": kept, "report": self._report(state, kept, gone)}

    async def _really_gone(self, candidates: list[Finding], year: int, facts: dict) -> list:
        """Keep the risks from last year that this year's report no longer shows."""
        gone = []
        for finding in candidates:
            questions = [finding.statement, *(e.text[:500] for e in finding.evidence)]
            found = await self._search(finding.company, questions, year, 6)
            if reason := why_gone(finding, _dedupe(found, 24), facts):
                # Last year's findings were checked by code only, so the skeptic reads this one.
                finding = await self.challenge(finding)
                finding.change = YearChange(label="gone", basis=reason)
                if finding.verdict.label == "confirmed":
                    gone.append(finding)
        return gone

    @staticmethod
    def _cosines(now: list[Finding], before: list[Finding]) -> list[list[float]]:
        if not now or not before:
            return [[] for _ in now]
        from .store import embed_now

        vectors = np.array(embed_now([f"{f.title}. {f.statement}" for f in [*now, *before]]))
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        return (vectors[: len(now)] @ vectors[len(now) :].T).tolist()

    def _report(self, state: State, kept: list[Finding], gone: list[Finding]) -> Report:
        company = get_company(state["company"])
        created = datetime.now(UTC)
        usage = self.llm.usage.model_copy(
            update={"tool_calls": self.tools.calls - self.calls_before}
        )
        for finding in [*state["findings"], *gone]:
            finding.statement = readable_amounts(finding.statement)
            finding.first_version = readable_amounts(finding.first_version)
            if finding.verdict:
                finding.verdict.reason = readable_amounts(finding.verdict.reason)
        ranked = sorted(kept, key=lambda f: (RANK[f.severity], CERTAINTY[f.verdict.label], f.topic))
        return Report(
            run_id=f"{company.ticker}-{created:%Y%m%d-%H%M%S}",
            created_at=created.isoformat(timespec="seconds"),
            company=company.ticker,
            company_name=company.name,
            fiscal_year=state["fiscal_year"],
            previous_year=company.previous.fiscal_year if company.previous else None,
            model=get_settings().model_name,
            fingerprint=fingerprint(get_settings().model_name),
            findings=ranked,
            rejected=[f for f in state["findings"] if f.verdict and f.verdict.label == "rejected"],
            gone=gone,
            key_figures=key_figures(company.ticker, load_facts(company.ticker)),
            notes=state["notes"],
            usage=usage,
        )

    async def write_report(self, state: State) -> dict:
        from .report import save_report

        path = save_report(state["report"])
        self.event("write_report", f"Saved {path.name}")
        return {}

    # ---- Wiring ------------------------------------------------------------------------

    def build(self):
        graph = StateGraph(State)
        for node in (
            self.finance,
            self.risk,
            self.check_numbers,
            self.skeptic,
            self.compare_years,
            self.write_report,
        ):
            graph.add_node(node.__name__, node)
        graph.add_edge(START, "finance")
        graph.add_edge(START, "risk")
        graph.add_edge(["finance", "risk"], "check_numbers")
        graph.add_edge("check_numbers", "skeptic")
        graph.add_conditional_edges("skeptic", self.route, ["finance", "risk", "compare_years"])
        graph.add_edge("compare_years", "write_report")
        graph.add_edge("write_report", END)
        return graph.compile()

    async def review(self, ticker: str) -> Report:
        company = get_company(ticker)
        state = await self.build().ainvoke(
            {
                "company": company.ticker,
                "fiscal_year": company.latest.fiscal_year,
                "attempts": 0,
                "findings": [],
                "notes": [],
                "report": None,
            }
        )
        return state["report"]
