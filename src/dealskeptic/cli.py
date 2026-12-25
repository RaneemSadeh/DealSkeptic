"""Command line: dealskeptic fetch | ingest | mcp | review | serve | eval | gate"""

import argparse
import asyncio
import sys
import time

from .companies import load_companies
from .config import get_settings


def cmd_fetch(_args) -> int:
    from .sec import SecBlocked, fetch_facts, fetch_filings

    todo = fetch_filings()
    for company in load_companies().values():
        try:
            metrics = fetch_facts(company)["metrics"]
            print(f"{company.ticker}: {len(metrics)} official figures saved")
        except SecBlocked as error:
            todo.append(str(error))
    if todo:
        print("\nThe SEC did not allow every download. Do these by hand:\n" + "\n".join(todo))
        return 1
    print("All reports are in data/filings")
    return 0


def cmd_ingest(args) -> int:
    from .store import Store, read_all_passages

    started = time.time()
    passages = read_all_passages(refresh=args.refresh)
    reports = {(p.company, p.fiscal_year) for p in passages}
    print(f"{len(passages)} passages from {len(reports)} reports")
    store = Store()
    print(f"{store.rebuild(passages)} passages indexed in {time.time() - started:.0f}s")
    store.close()
    return 0


def cmd_mcp(_args) -> int:
    from .mcp_server import serve

    serve()
    return 0


async def run_review(ticker: str, on_event=lambda stage, text: None):
    from .graph import DealTeam
    from .llm import create_llm
    from .report import log_failed_review
    from .tools import connect

    llm = create_llm()
    try:
        async with connect() as tools:
            return await DealTeam(llm, tools, on_event).review(ticker)
    except BaseException as error:  # also when the server stops in the middle of a review
        log_failed_review(ticker, llm.usage, error)
        raise
    finally:
        await llm.close()


def cmd_review(args) -> int:
    from .report import to_markdown

    def show(stage: str, text: str) -> None:
        print(f"  [{stage}] {text}", file=sys.stderr, flush=True)

    report = asyncio.run(run_review(args.company.upper(), show))
    print(to_markdown(report))
    print(f"Saved in {get_settings().runs_dir / report.run_id}", file=sys.stderr)
    return 0


def cmd_serve(_args) -> int:
    import uvicorn

    settings = get_settings()
    uvicorn.run("dealskeptic.api:app", host=settings.api_host, port=settings.api_port)
    return 0


def cmd_eval(args) -> int:
    from .evaluate import run_evals

    return asyncio.run(run_evals(args.only))


def cmd_gate(_args) -> int:
    from .evaluate import gate

    problems = gate()
    print("\n".join(f"FAIL  {p}" for p in problems) or "PASS  All scores are within the limits")
    return 1 if problems else 0


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to a legacy encoding
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="dealskeptic", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch", help="download the reports and official figures from the SEC")
    ingest = commands.add_parser("ingest", help="split the reports and fill the database")
    ingest.add_argument("--refresh", action="store_true", help="split the reports again")
    commands.add_parser("mcp", help="start the MCP server")
    review = commands.add_parser("review", help="review one company")
    review.add_argument("company", choices=[*load_companies(), *map(str.lower, load_companies())])
    commands.add_parser("serve", help="start the web app")
    evaluate = commands.add_parser("eval", help="measure quality against the test lists")
    evaluate.add_argument("--only", choices=["skeptic", "recall"], help="run one part")
    commands.add_parser("gate", help="fail if the saved scores are below the limits")
    args = parser.parse_args()
    handler = {
        "fetch": cmd_fetch,
        "ingest": cmd_ingest,
        "mcp": cmd_mcp,
        "review": cmd_review,
        "serve": cmd_serve,
        "eval": cmd_eval,
        "gate": cmd_gate,
    }[args.command]
    sys.exit(handler(args))
