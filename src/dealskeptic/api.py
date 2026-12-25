"""The web app: start a review, follow it live, read the report."""

import asyncio
import json
import re
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .cli import run_review
from .companies import load_companies
from .config import get_settings
from .report import list_reports, spent_today, to_markdown

WEB = Path(__file__).parent / "web"
RUN_ID = re.compile(r"^[A-Z]{1,6}-\d{8}-\d{6}$")

app = FastAPI(title="DealSkeptic", version="1.0.0")


@app.middleware("http")
async def always_fresh(request: Request, call_next):
    """Browsers may keep the files, but must ask first whether there is a newer version."""
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


class Job(BaseModel):
    id: str
    company: str
    status: str = "running"  # running, done or failed
    events: list[dict] = []
    run_id: str | None = None
    error: str | None = None


class ReviewRequest(BaseModel):
    company: str


jobs: dict[str, Job] = {}
tasks: set[asyncio.Task] = set()


async def _run(job: Job) -> None:
    def on_event(stage: str, text: str) -> None:
        job.events.append({"stage": stage, "text": text})

    try:
        report = await run_review(job.company, on_event)
        job.run_id, job.status = report.run_id, "done"
    except Exception as error:  # the page must learn about any failure
        job.error, job.status = str(error) or type(error).__name__, "failed"


def _report(run_id: str):
    if not RUN_ID.match(run_id):
        raise HTTPException(404, "No such report")
    report = next((r for r in list_reports() if r.run_id == run_id), None)
    if not report:
        raise HTTPException(404, "No such report")
    return report


@app.get("/healthz")
def health() -> dict:
    settings = get_settings()
    return {"status": "ok", "model": settings.model_name, "reviews": settings.reviews_enabled}


@app.get("/api/companies")
def companies() -> list[dict]:
    latest: dict[str, str] = {}
    for report in list_reports():
        latest.setdefault(report.company, report.run_id)
    return [
        {
            "ticker": c.ticker,
            "name": c.name,
            "fiscal_year": c.latest.fiscal_year,
            "filings": [f.model_dump() for f in c.filings],
            "latest_report": latest.get(c.ticker),
        }
        for c in load_companies().values()
    ]


@app.post("/api/reviews", status_code=202)
async def start_review(request: ReviewRequest) -> Job:
    if not get_settings().reviews_enabled:
        raise HTTPException(403, "This public copy only shows saved reports.")
    ticker = request.company.upper()
    if ticker not in load_companies():
        raise HTTPException(404, "Unknown company")
    if any(j.status == "running" for j in jobs.values()):
        raise HTTPException(409, "Another review is running. Try again when it is finished.")
    if spent_today() >= get_settings().daily_budget_usd:
        raise HTTPException(429, "Today's spending limit is reached. Saved reports still work.")
    job = Job(id=uuid.uuid4().hex[:12], company=ticker)
    jobs[job.id] = job
    task = asyncio.create_task(_run(job))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return job


@app.get("/api/reviews/{job_id}")
def review_status(job_id: str) -> Job:
    if job_id not in jobs:
        raise HTTPException(404, "No such review")
    return jobs[job_id]


@app.get("/api/reports/{run_id}")
def report_json(run_id: str) -> dict:
    return _report(run_id).model_dump()


@app.get("/api/reports/{run_id}/markdown", response_class=PlainTextResponse)
def report_markdown(run_id: str) -> str:
    return to_markdown(_report(run_id))


@app.get("/api/scores")
def scores() -> dict:
    path = get_settings().evals_dir / "results.json"
    if not path.exists():
        raise HTTPException(404, "No scores yet. Run: dealskeptic eval")
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/")
def home() -> FileResponse:
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")
