from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from dealskeptic import api
from dealskeptic.models import Usage


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(api.get_settings(), "runs_dir", tmp_path)
    api.jobs.clear()
    return TestClient(api.app)


def test_browsers_ask_for_a_newer_version(client):
    first = client.get("/static/app.js")
    assert first.headers["cache-control"] == "no-cache"
    again = client.get("/static/app.js", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304


def test_page_and_companies(client):
    assert "DealSkeptic" in client.get("/").text
    assert [c["ticker"] for c in client.get("/api/companies").json()] == ["CRUS", "SWKS", "QRVO"]


@pytest.mark.parametrize("bad", ["..%2F..%2F.env", "SWKS", "SWKS-20260101-000000"])
def test_unknown_reports_are_404(client, bad):
    assert client.get(f"/api/reports/{bad}").status_code == 404


def test_unknown_company_is_404(client):
    assert client.post("/api/reviews", json={"company": "AAPL"}).status_code == 404


def test_one_review_at_a_time(client):
    api.jobs["x"] = api.Job(id="x", company="SWKS")
    assert client.post("/api/reviews", json={"company": "SWKS"}).status_code == 409


def test_daily_spending_limit(client, monkeypatch):
    monkeypatch.setattr(api, "spent_today", lambda: 99.0)
    assert client.post("/api/reviews", json={"company": "SWKS"}).status_code == 429


def test_failed_review_reports_its_error(client, monkeypatch):
    async def broken(*_):
        raise RuntimeError("Ollama is not running")

    monkeypatch.setattr(api, "run_review", broken)
    with client:
        job = client.post("/api/reviews", json={"company": "SWKS"}).json()
        status = client.get(f"/api/reviews/{job['id']}").json()
    assert status["status"] == "failed" and "Ollama" in status["error"]


async def test_a_review_that_fails_halfway_still_counts_as_spending(monkeypatch, tmp_path):
    class Broken:
        usage = Usage(calls=3, cost_usd=1.25)

        async def close(self):
            pass

    @asynccontextmanager
    async def no_tools():
        raise RuntimeError("database is gone")
        yield

    monkeypatch.setattr(api.get_settings(), "runs_dir", tmp_path)
    monkeypatch.setattr("dealskeptic.llm.create_llm", Broken)
    monkeypatch.setattr("dealskeptic.tools.connect", no_tools)
    with pytest.raises(RuntimeError, match="database is gone"):
        await api.run_review("SWKS", lambda stage, text: None)
    assert api.spent_today() == 1.25


def test_a_stranger_sees_the_three_example_reports(client):
    companies = client.get("/api/companies").json()
    assert all(c["latest_report"] for c in companies)
    for company in companies:
        report = client.get(f"/api/reports/{company['latest_report']}").json()
        assert report["company"] == company["ticker"] and report["findings"]


def test_the_example_reports_are_the_ones_that_were_scored(client):
    runs = client.get("/api/scores").json()["runs"]
    shown = {c["ticker"]: c["latest_report"] for c in client.get("/api/companies").json()}
    assert {ticker: run["run_id"] for ticker, run in runs.items()} == shown


def test_a_public_copy_shows_reports_but_starts_no_reviews(client, monkeypatch):
    assert client.get("/healthz").json()["reviews"] is True
    monkeypatch.setattr(api.get_settings(), "reviews_enabled", False)
    assert client.get("/healthz").json()["reviews"] is False
    assert client.post("/api/reviews", json={"company": "SWKS"}).status_code == 403
    assert not api.jobs
    assert all(c["latest_report"] for c in client.get("/api/companies").json())
