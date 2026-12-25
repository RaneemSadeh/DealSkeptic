import pytest

from dealskeptic.graph import DealTeam
from dealskeptic.models import Evidence, Figure, Finding
from dealskeptic.numbers import (
    check_directions,
    check_finding,
    check_in_passages,
    check_with_sec,
    check_years,
    readable_amounts,
)


def figure(metric, value, unit="millions", year=2026):
    return Figure(metric=metric, value=value, unit=unit, fiscal_year=year)


def finding(statement, text, figures=()):
    evidence = Evidence(
        id="x", section="Item 7", fiscal_year=2026, source_url="https://www.sec.gov/", text=text
    )
    return Finding(
        id="F1",
        company="SWKS",
        fiscal_year=2026,
        agent="finance",
        topic="earnings",
        title="t",
        statement=statement,
        severity="high",
        evidence=[evidence],
        figures=list(figures),
    )


@pytest.mark.parametrize(
    ("claimed", "status", "words"),
    [
        (figure("revenue", 3959.6), "match", "$3,959.6 million"),
        (figure("revenue", 3.96, "billions"), "match", "$3,959.6 million"),
        (figure("revenue", 3459.6), "mismatch", "Wrong amount"),
        (figure("operating_cash_flow", 1300.8), "mismatch", "Wrong period"),
        (figure("inventory", 1070.0, "billions"), "mismatch", "Wrong unit"),
        (figure("revenue", 61, "percent"), "not_available", "Not a standard"),
        (figure("other", 12), "not_available", "Not a standard"),
    ],
)
def test_amount_unit_and_period(claimed, status, words):
    check = check_with_sec(claimed, "SWKS")
    assert check.status == status
    assert words in check.detail


def test_loss_written_as_a_positive_number_matches():
    facts = {
        "metrics": {"net_income": {"2026-10-02": {"value": -70322000, "tag": "NetIncomeLoss"}}}
    }
    assert check_with_sec(figure("net_income", 70.3), "SWKS", facts).status == "match"


def test_figure_in_table_units_is_found():
    f = finding("Sales were $1,997.4 million, up 5%.", "Net sales | 1,997,379 | 5%")
    f.company = "CRUS"  # its tables are in thousands
    assert [c.status for c in check_in_passages(f)] == ["match", "match"]


def test_figure_that_is_not_printed_is_flagged():
    f = finding("One customer was 71 percent of sales.", "Apple was 91 percent of sales.")
    assert check_in_passages(f)[0].status == "mismatch"


def test_segment_figure_is_not_called_wrong():
    f = finding(
        "Segment revenue was $421.7 million.", "Revenue | $421.7", [figure("revenue", 421.7)]
    )
    check = check_finding(f)[0]
    assert check.status == "not_available" and "part of it" in check.detail


def test_wrong_sec_figure_is_rejected_without_a_model():
    f = finding("Revenue was $3,459.6 million.", "Revenue rose.", [figure("revenue", 3459.6)])
    verdict = DealTeam.rule_by_numbers(f).verdict
    assert verdict.label == "rejected" and verdict.decided_by == "number_check"
    assert "$3,959.6 million" in verdict.reason


TABLE = (
    "(In thousands) | Fiscal 2026 | Fiscal 2025 | Change\n"
    "Operating loss | (42,253) | (55,842) | 13,589"
)
LIST = (
    "In fiscal 2026, 2025 and 2024, Apple was 91 percent, 89 percent and 87 percent, respectively."
)


@pytest.mark.parametrize(
    ("statement", "text", "wrong"),
    [
        ("The loss was $42.3 million in fiscal 2025 and $55.8 million in 2026.", TABLE, 2),
        ("The loss was $42.3 million in fiscal 2026.", TABLE, 0),
        ("Apple fell from 91 percent in fiscal 2024 to 87 percent in fiscal 2026.", LIST, 2),
        ("Apple rose from 87 percent in fiscal 2024 to 91 percent in fiscal 2026.", LIST, 0),
        # The same number is also printed in plain text, so the year is not certain.
        ("Apple was 91 percent in fiscal 2024.", LIST + " Earlier it was 91 percent too.", 0),
    ],
)
def test_figure_from_the_wrong_year_is_found_in_tables_and_lists(statement, text, wrong):
    assert len(check_years(finding(statement, text))) == wrong


@pytest.mark.parametrize(
    ("statement", "wrong"),
    [
        ("Cash flow was $650.6 million, down from $444.4 million in fiscal 2025.", True),
        ("Apple was 91% of total net sales, down from 89% in fiscal 2025.", True),
        ("Inventory fell from $754.7 to $1,070.0 million.", True),
        (
            "Revenue rose 1.1% in fiscal 2026 to $3,678.5 million, compared to $3,719.0.",
            True,
        ),
        (
            "Revenue fell 1.1% in fiscal 2026 to $3,678.5 million, compared to $3,719.0.",
            False,
        ),
        (
            "The tax rate fell to 16.6 percent in fiscal 2026 from 25.5 percent in 2025.",
            False,
        ),
        ("Benefits increased from $145.7 million as of March 29, 2025 to $154.6 million.", False),
        ("It may borrow up to $10.0 million, compared to $25.0 million before.", False),
        ("Revenue was $5 million, while margin went down from 7%.", False),
    ],
)
def test_up_must_mean_up(statement, wrong):
    checks = check_directions(finding(statement, ""))
    assert [c.detail.startswith("Wrong direction") for c in checks] == [True] * wrong


def test_a_table_in_thousands_is_not_read_as_millions():
    table = "(no unit here) | 2026 | 2025\nLoss on write-off of long-lived assets | 76 | 382"
    wrong = finding("A $382 million write-off in fiscal 2025.", table)
    right = finding("A $382 thousand write-off in fiscal 2025.", table)
    wrong.company = right.company = "CRUS"
    assert [c.status for c in check_in_passages(wrong)] == ["mismatch"]
    assert [c.status for c in check_in_passages(right)] == ["match"]


@pytest.mark.parametrize(
    ("statement", "status"),
    [
        ("Cash flow rose $206.2 million, from $444.4 million to $650.6 million.", "match"),
        ("Cash flow rose 46.4%, from $444.4 million to $650.6 million.", "match"),
        ("Cash flow rose $306.2 million, from $444.4 million to $650.6 million.", "mismatch"),
        ("Cash flow rose 56.4%, from $444.4 million to $650.6 million.", "mismatch"),
    ],
)
def test_sums_worked_out_from_printed_figures_are_checked(statement, status):
    checks = check_in_passages(finding(statement, "It was $650.6 million, and $444.4 million."))
    assert sum(c.status == "mismatch" for c in checks) == (status == "mismatch")


def test_a_figure_that_is_not_in_the_claim_cannot_reject_it():
    text = "Cash flow from operations was $549.9 million."
    f = finding(text, text, [figure("cash", 549900000, "thousands")])  # the model's slip
    assert DealTeam.rule_by_numbers(f).verdict is None


def test_amounts_are_easy_to_read():
    text = "Commitments were $354,230 thousand and fees $950 thousand, or $5.2 million."
    expected = "Commitments were $354.2 million and fees $950 thousand, or $5.2 million."
    assert readable_amounts(text) == expected
