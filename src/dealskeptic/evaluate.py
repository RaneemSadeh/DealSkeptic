"""Measure the deal team against lists that were written before the agents existed.

- Planted errors: 20 false findings. How many does the team reject?
- True findings: 20 correct ones. How many does it reject by mistake?
- Known risks: how many real red flags reach the report?

Finished cases are saved as they come, so a stopped run carries on where it was.
"""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from .companies import load_companies
from .config import get_settings
from .graph import DealTeam
from .llm import create_llm
from .models import Evidence, Figure, Finding, Report
from .prompts import TOPICS, fingerprint
from .report import list_reports
from .store import read_all_passages
from .tools import connect

DATASETS = ("planted_errors", "true_findings", "known_risks")


def load(name: str) -> dict:
    return json.loads((get_settings().evals_dir / f"{name}.json").read_text(encoding="utf-8"))


def dataset_hash() -> str:
    folder = get_settings().evals_dir
    # Normalise line endings: Git may check files out differently on Windows.
    joined = "".join((folder / f"{n}.json").read_text(encoding="utf-8") for n in DATASETS)
    return hashlib.sha256(joined.encode()).hexdigest()[:16]


def to_finding(case: dict, passages: list) -> Finding:
    """Turn a test case into a finding that cites the real passages holding its quotes."""
    evidence = []
    for quote in case["evidence_quotes"]:
        hit = next(
            p
            for p in passages
            if p.company == case["company"]
            and p.fiscal_year == case["fiscal_year"]
            and quote in p.text
        )
        evidence.append(Evidence(**hit.model_dump()))
    return Finding(
        id=case["id"],
        company=case["company"],
        fiscal_year=case["fiscal_year"],
        agent=TOPICS[case["topic"]].agent,
        topic=case["topic"],
        title=case["title"],
        statement=case["statement"],
        severity="high",
        evidence=evidence,
        figures=[Figure(**f) for f in case["figures"]],
    )


def matches(risk: dict, finding: Finding) -> bool:
    text = f"{finding.title} {finding.statement}"
    return finding.company == risk["company"] and all(
        re.search(pattern, text, re.I) for pattern in risk["match"]
    )


async def judge_cases(team: DealTeam, stamp: str) -> list[dict]:
    path = get_settings().runs_dir / f"eval-{stamp}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    done = {}
    if path.exists():
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        done = {row["id"]: row for row in rows}
    passages = read_all_passages()
    results = []
    for kind in ("planted_errors", "true_findings"):
        for case in load(kind)["findings"]:
            if case["id"] not in done:
                finding = team.rule_by_numbers(to_finding(case, passages))
                if not finding.verdict:
                    finding = await team.challenge(finding)
                row = {
                    "id": case["id"],
                    "kind": kind,
                    "company": case["company"],
                    "error": case.get("error"),
                    "statement": case["statement"],
                    "label": finding.verdict.label,
                    "decided_by": finding.verdict.decided_by,
                    "reason": finding.verdict.reason,
                }
                with path.open("a", encoding="utf-8") as out:
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                done[case["id"]] = row
                wanted = (row["label"] == "rejected") == (kind == "planted_errors")
                print(
                    f"{'ok  ' if wanted else 'MISS'} {row['id']} {row['label']:<9} "
                    f"{row['decided_by']:<12} {row['reason'][:110]}",
                    flush=True,
                )
            results.append(done[case["id"]])
    return results


def score_cases(rows: list[dict]) -> dict:
    planted = [r for r in rows if r["kind"] == "planted_errors"]
    true = [r for r in rows if r["kind"] == "true_findings"]
    caught = [r for r in planted if r["label"] == "rejected"]
    return {
        "planted": len(planted),
        "caught": len(caught),
        "caught_by_code": sum(r["decided_by"] == "number_check" for r in caught),
        "caught_by_skeptic": sum(r["decided_by"] == "skeptic" for r in caught),
        "true": len(true),
        "wrongly_rejected": sum(r["label"] == "rejected" for r in true),
        "cases": rows,
    }


def score_recall(reports: dict[str, Report]) -> dict:
    rows = []
    for risk in load("known_risks")["risks"]:
        report = reports[risk["company"]]
        hit = next((f for f in report.findings if matches(risk, f)), None)
        lost = next((f for f in report.rejected if matches(risk, f)), None)
        rows.append(
            {
                "id": risk["id"],
                "company": risk["company"],
                "risk": risk["risk"],
                "found": hit is not None,
                "finding": hit.statement if hit else None,
                "rejected_instead": lost.statement if lost and not hit else None,
            }
        )
    by_company = {
        ticker: {
            "found": sum(r["found"] for r in rows if r["company"] == ticker),
            "known": sum(r["company"] == ticker for r in rows),
            "held_out": load_companies()[ticker].role == "held_out",
        }
        for ticker in load_companies()
    }
    return {
        "known": len(rows),
        "found": sum(r["found"] for r in rows),
        "by_company": by_company,
        "risks": rows,
    }


async def run_evals(only: str | None = None) -> int:
    settings = get_settings()
    stamp = fingerprint(settings.model_name)
    path = settings.evals_dir / "results.json"
    results = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if results.get("fingerprint") != stamp or results.get("dataset") != dataset_hash():
        results = {}  # scores from other prompts or tests must not be mixed in
    results |= {
        "fingerprint": stamp,
        "dataset": dataset_hash(),
        "model": settings.model_name,
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    llm = create_llm()
    try:
        async with connect() as tools:
            team = DealTeam(llm, tools, lambda stage, text: print(f"  [{stage}] {text}"))
            if only != "recall":
                results["skeptic"] = score_cases(await judge_cases(team, stamp))
            if only != "skeptic":
                reports = {}
                for ticker in load_companies():
                    saved = [
                        r for r in list_reports() if r.company == ticker and r.fingerprint == stamp
                    ]
                    if saved:
                        reports[ticker] = saved[0]
                    else:
                        fresh = create_llm()
                        reports[ticker] = await DealTeam(fresh, tools, team.event).review(ticker)
                        await fresh.close()
                results["recall"] = score_recall(reports)
                results["runs"] = {
                    t: {
                        "run_id": r.run_id,
                        "findings": len(r.findings),
                        "rejected": len(r.rejected),
                        **r.usage.model_dump(),
                    }
                    for t, r in reports.items()
                }
    finally:
        await llm.close()
    path.write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if "skeptic" in results:
        s = results["skeptic"]
        print(
            f"\nPlanted errors caught: {s['caught']} of {s['planted']} "
            f"({s['caught_by_code']} by code, {s['caught_by_skeptic']} by the skeptic)"
        )
        print(f"True findings wrongly rejected: {s['wrongly_rejected']} of {s['true']}")
    if "recall" in results:
        r = results["recall"]
        print(f"Known risks found: {r['found']} of {r['known']} {r['by_company']}")
    return 0


def gate(results: dict | None = None, limits: dict | None = None) -> list[str]:
    """Return the reasons to block a release. An empty list means it may go ahead."""
    try:
        results = results or load("results")
        limits = limits or load("limits")
    except FileNotFoundError as error:
        return [f"{Path(error.filename).name} is missing. Run: dealskeptic eval"]
    problems = []
    if results["fingerprint"] != fingerprint(results["model"]):
        problems.append("Prompts changed after the scores were measured. Run: dealskeptic eval")
    if results["dataset"] != dataset_hash():
        problems.append(
            "The test lists changed after the scores were measured. Run: dealskeptic eval"
        )
    if "skeptic" not in results or "recall" not in results:
        return [*problems, "Some scores are missing. Run: dealskeptic eval"]
    skeptic, recall = results["skeptic"], results["recall"]
    if skeptic["caught"] < limits["min_planted_caught"]:
        problems.append(
            f"Planted errors caught: {skeptic['caught']}, limit {limits['min_planted_caught']}"
        )
    if skeptic["wrongly_rejected"] > limits["max_true_rejected"]:
        problems.append(
            f"True findings wrongly rejected: {skeptic['wrongly_rejected']}, "
            f"limit {limits['max_true_rejected']}"
        )
    share = recall["found"] / recall["known"]
    if share < limits["min_known_risks_found"]:
        problems.append(
            f"Known risks found: {share:.0%}, limit {limits['min_known_risks_found']:.0%}"
        )
    return problems
