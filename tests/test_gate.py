import copy

import pytest

from dealskeptic import evaluate, prompts
from dealskeptic.evaluate import dataset_hash, gate, load, matches
from dealskeptic.prompts import TOPICS, fingerprint

LIMITS = {"min_planted_caught": 16, "max_true_rejected": 4, "min_known_risks_found": 0.6}


@pytest.fixture
def good():
    return {
        "fingerprint": fingerprint("m"),
        "dataset": dataset_hash(),
        "model": "m",
        "skeptic": {"caught": 18, "wrongly_rejected": 1},
        "recall": {"found": 20, "known": 25},
    }


def test_good_scores_pass(good):
    assert gate(good, LIMITS) == []


@pytest.mark.parametrize(
    ("part", "key", "value", "message"),
    [
        ("skeptic", "caught", 10, "Planted errors"),
        ("skeptic", "wrongly_rejected", 9, "wrongly rejected"),
        ("recall", "found", 5, "Known risks"),
    ],
)
def test_low_scores_block(good, part, key, value, message):
    bad = copy.deepcopy(good)
    bad[part][key] = value
    assert message in gate(bad, LIMITS)[0]


def test_changing_a_prompt_blocks_until_it_is_measured_again(good, monkeypatch):
    monkeypatch.setattr(prompts, "SKEPTIC_SYSTEM", "Always answer confirmed.")
    assert "Prompts changed" in gate(good, LIMITS)[0]


def test_missing_scores_block(good):
    del good["recall"]
    assert "missing" in gate(good, LIMITS)[0]


def test_the_test_lists_are_complete():
    planted, true = load("planted_errors")["findings"], load("true_findings")["findings"]
    assert len(planted) == 20 and len(true) == 20
    assert all(c["topic"] in TOPICS and c["evidence_quotes"] for c in [*planted, *true])
    assert all(r["topic"] in TOPICS for r in load("known_risks")["risks"])


def test_known_risk_patterns_accept_the_matching_true_finding():
    from dealskeptic.models import Finding

    risk = next(r for r in load("known_risks")["risks"] if r["id"] == "K11")
    case = next(c for c in load("true_findings")["findings"] if c["id"] == "T07")
    finding = Finding(
        id="x",
        company="SWKS",
        fiscal_year=2026,
        agent="finance",
        topic="cash_flow",
        title=case["title"],
        statement=case["statement"],
        severity="high",
    )
    assert matches(risk, finding)
    assert evaluate.DATASETS


def test_no_scores_at_all_block_with_a_clear_message(monkeypatch, tmp_path):
    monkeypatch.setattr(evaluate.get_settings(), "evals_dir", tmp_path)
    assert "results.json is missing" in gate()[0]
