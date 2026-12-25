"""Save a report as JSON (for the web page) and Markdown (to read or paste), and log the run."""

import json
from datetime import UTC, datetime
from pathlib import Path

from .config import get_settings
from .models import Finding, Report, Usage
from .prompts import TOPICS

MARK = {"confirmed": "Confirmed", "unproven": "Unproven", "rejected": "Rejected"}


def _money(value: float) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value) / 1e6:,.1f}M"


def _finding(number: int, f: Finding) -> str:
    links = " ".join(
        f"[{f.company} {e.fiscal_year}, {e.section.split('.')[0]}, p. {e.page}]({e.source_url})"
        for e in f.evidence
    )
    lines = [
        f"### {number}. {f.severity.upper()}: {f.title}",
        "",
        f"**Finding:** {f.statement}",
        "",
        f"**Evidence:** {links}",
        "",
        f"**Skeptic:** {MARK[f.verdict.label]}. {f.verdict.reason}",
        "",
    ]
    sec = [c for c in f.checks if c.source == "sec" and c.status == "match"]
    if sec:
        lines += [f"**Number check:** {'; '.join(f'{c.claim}: {c.detail}' for c in sec)}", ""]
    else:
        lines += ["**Number check:** Not in SEC data. Checked against the passage only.", ""]
    if f.change:
        lines += [
            f"**Compared with last year:** {f.change.label.capitalize()}. {f.change.basis}.",
            "",
        ]
    if f.first_version:
        lines += [f"**First version, rejected:** ~~{f.first_version}~~ {f.first_rejection}", ""]
    if f.question:
        lines += [f"**Ask management:** {f.question}", ""]
    return "\n".join(lines)


def to_markdown(r: Report) -> str:
    lines = [
        f"# {r.company_name}: red flags in fiscal {r.fiscal_year}",
        "",
        f"{len(r.findings)} findings survived the skeptic. {len(r.rejected)} were rejected. "
        f"Model: {r.model}. A person must still judge every finding.",
        "",
        "## Official figures (SEC data)",
        "",
        f"| Figure | Fiscal {r.fiscal_year} | Fiscal {r.previous_year} | Change |",
        "| --- | ---: | ---: | ---: |",
    ]
    for k in r.key_figures:
        before = _money(k.previous) if k.previous is not None else "n/a"
        change = f"{k.change_pct:+.1f}%" if k.change_pct is not None else "n/a"
        lines.append(f"| {k.label} | {_money(k.current)} | {before} | {change} |")
    lines += ["", "## Red flags", ""]
    lines += [_finding(i, f) for i, f in enumerate(r.findings, 1)]
    if r.gone:
        lines += ["## Red flags from last year that are gone", ""]
        lines += [f"- {TOPICS[f.topic].label}: {f.statement}" for f in r.gone] + [""]
    if r.rejected:
        lines += ["## Rejected by the skeptic", ""]
        lines += [
            f"- {'True, but not a problem: ' if f.verdict.routine else 'Wrong or not proven: '}"
            f"~~{f.statement}~~ {f.verdict.reason}"
            for f in r.rejected
        ] + [""]
    if r.notes:
        lines += ["## Not covered", "", *(f"- {note}." for note in r.notes), ""]
    u = r.usage
    lines += [
        "---",
        "",
        f"{u.calls} model calls, {u.tool_calls} document searches, "
        f"{u.input_tokens + u.output_tokens:,} tokens, ${u.cost_usd:.2f}.",
        "",
    ]
    return "\n".join(lines)


def save_report(report: Report) -> Path:
    folder = get_settings().runs_dir / report.run_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(report.model_dump_json(indent=1), encoding="utf-8")
    (folder / "report.md").write_text(to_markdown(report), encoding="utf-8")
    ledger = {
        "run_id": report.run_id,
        "created_at": report.created_at,
        "company": report.company,
        "model": report.model,
        **report.usage.model_dump(),
        "verdicts": [
            {"id": f.id, "label": f.verdict.label, "by": f.verdict.decided_by}
            for f in [*report.findings, *report.rejected]
        ],
    }
    _log(ledger)
    return folder


def _log(row: dict) -> None:
    get_settings().runs_dir.mkdir(parents=True, exist_ok=True)
    with (get_settings().runs_dir / "ledger.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps(row) + "\n")


def log_failed_review(company: str, usage: Usage, error: BaseException) -> None:
    """A review that stopped halfway still cost money, so it counts towards the daily limit."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    failed = {"run_id": None, "created_at": now, "company": company}
    _log(failed | usage.model_dump() | {"error": f"{type(error).__name__}: {error}"[:300]})


def spent_today() -> float:
    path = get_settings().runs_dir / "ledger.jsonl"
    if not path.exists():
        return 0.0
    today = datetime.now(UTC).date().isoformat()
    rows = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines())
    return sum(r["cost_usd"] for r in rows if r["created_at"].startswith(today))


def list_reports() -> list[Report]:
    """Reports made here, plus the examples that come with the project."""
    settings = get_settings()
    reports = []
    for path in [
        *settings.runs_dir.glob("*/report.json"),
        *settings.examples_dir.glob("*.json"),
    ]:
        try:
            reports.append(Report.model_validate_json(path.read_text(encoding="utf-8")))
        except ValueError:
            continue  # written by an older version
    return sorted(reports, key=lambda r: r.created_at, reverse=True)
