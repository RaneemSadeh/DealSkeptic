import pytest

from dealskeptic.compare import compare, key_figures, why_gone
from dealskeptic.models import Evidence, Figure, Finding
from dealskeptic.numbers import check_with_sec
from dealskeptic.sec import load_facts


def make(year, topic, title, severity="medium", figures=()):
    return Finding(
        id=f"{year}-{title}",
        company="SWKS",
        fiscal_year=year,
        agent="finance",
        topic=topic,
        title=title,
        statement=title,
        severity=severity,
        figures=list(figures),
    )


def cash(value, year):
    return Figure(metric="operating_cash_flow", value=value, unit="millions", fiscal_year=year)


def test_new_worse_unchanged_and_gone():
    now = [
        make(2026, "cash_flow", "Operating cash flow fell", figures=[cash(549.9, 2026)]),
        make(2026, "customers", "Depends on one customer"),
        make(2026, "legal", "Class action continues", "high"),
        make(2026, "strategic", "Integration of Qorvo"),
    ]
    before = [
        make(2025, "cash_flow", "Operating cash flow fell", figures=[cash(1300.8, 2025)]),
        make(2025, "customers", "Depends on one customer"),
        make(2025, "legal", "Class action filed", "medium"),
        make(2025, "one_off", "Chief executive transition charge"),
    ]
    for finding in (now[0], before[0]):
        finding.checks = [check_with_sec(finding.figures[0], "SWKS")]
    same = [[1.0 if i == j else 0.1 for j in range(4)] for i in range(4)]
    same[3] = [0.1] * 4
    gone = compare(now, before, same, load_facts("SWKS"))
    assert [f.change.label for f in now] == ["worse", "unchanged", "worse", "new"]
    assert now[0].change.basis == "Operating cash flow fell 58% (SEC data)"
    assert now[2].change.basis == "Severity went from medium to high"
    assert [f.title for f in gone] == ["Chief executive transition charge"]


def test_different_topics_are_never_matched():
    now, before = [make(2026, "debt", "Same words")], [make(2025, "legal", "Same words")]
    compare(now, before, [[1.0]], load_facts("SWKS"))
    assert now[0].change.label == "new"


def test_key_figures_come_from_sec_data():
    figures = {k.metric: k for k in key_figures("SWKS", load_facts("SWKS"))}
    assert figures["operating_cash_flow"].current == 549_900_000
    assert figures["operating_cash_flow"].change_pct == -57.7


def test_a_label_never_uses_a_figure_that_did_not_match_sec_data():
    now = make(2026, "customers", "Depends on one customer", figures=[cash(91, 2026)])
    now.checks = [check_with_sec(now.figures[0], "SWKS")]  # a mismatch
    before = make(2025, "customers", "Depends on one customer")
    compare([now], [before], [[1.0]], load_facts("SWKS"))
    assert now.change.basis == "Also a red flag last year"


def passage(text):
    return Evidence(id="p", section="s", fiscal_year=2026, source_url="u", text=text)


def test_gone_needs_proof():
    before = make(2025, "suppliers", "Wafers come from two factories")
    before.evidence = [passage("Most wafers come from factories in Taiwan and Singapore.")]
    before.statement = "The company depends on two factories, in Taiwan and Singapore."
    same = passage("Most of our wafers still come from factories in Taiwan and Singapore.")
    other = passage("The board approved a new share buyback.")
    assert why_gone(before, [other, same], load_facts("SWKS")) is None
    assert "no passage like it" in why_gone(before, [other], load_facts("SWKS"))


@pytest.mark.parametrize(
    ("ticker", "amount", "gone"), [("CRUS", 444.4, True), ("SWKS", 1300.8, False)]
)
def test_an_official_figure_decides_first(ticker, amount, gone):
    """Cirrus's cash flow rose the year after, and Skyworks's fell."""
    before = make(2025, "cash_flow", "Weak cash flow", figures=[cash(amount, 2025)])
    before.company = ticker
    before.checks = [check_with_sec(before.figures[0], ticker)]
    reason = why_gone(before, [], load_facts(ticker))
    assert (reason is not None) == gone
