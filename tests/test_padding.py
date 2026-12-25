import pytest

from dealskeptic.evaluate import load
from dealskeptic.padding import kind_of_claim, same_claim


@pytest.mark.parametrize(
    ("statement", "kind"),
    [
        (
            "Management concluded that internal control was effective as of March 28, 2026.",
            "good_news",
        ),
        ("It has no pending matters that could have a material effect.", "good_news"),
        ("Internal control was assessed as effective, but has limits.", "good_news"),
        ("Internal control was assessed as not effective.", None),
        ("The auditor found no material weakness.", "good_news"),
        ("Management does not believe any lawsuit will have a material effect.", "good_news"),
        ("Internal control was not effective as of October 2, 2026.", None),
        ("New tariffs could materially harm our results in fiscal 2026.", "general"),
        ("Customers may cancel orders on short notice.", None),
        ("A 10% tariff could materially harm our results.", None),
        ("Revenue fell 3.1%.", None),
    ],
)
def test_kind_of_claim(statement, kind):
    assert kind_of_claim(statement) == kind


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("Cash flow from operations increased", "good_news"),
        ("Strong revenue growth may not last", None),
        ("Income tax expense increased", None),
        ("Inventory increased", None),
    ],
)
def test_a_headline_can_be_good_news(title, kind):
    assert kind_of_claim("It was $5 million.", title) == kind


def test_no_real_finding_is_called_padding():
    for case in load("true_findings")["findings"]:
        assert kind_of_claim(case["statement"], case["title"]) is None, case["statement"]


def test_twins_are_spotted_but_different_figures_are_not():
    a = "Apple was 91% of net sales in fiscal 2026."
    assert same_claim(a, "In fiscal 2026 Apple was 91% of net sales.")
    assert not same_claim(a, "Foxconn owed 39% of receivables in fiscal 2026.")
