from dealskeptic.reading import pair_respectively, with_reading_aid


def test_percentages_are_paired_with_the_right_year():
    text = (
        "During fiscal 2026, fiscal 2025, and fiscal 2024, Apple, in the aggregate accounted for "
        "61%, 67%, and 69% of the Company’s net revenue, respectively."
    )
    assert pair_respectively(text) == ["fiscal 2026 = 61%; fiscal 2025 = 67%; fiscal 2024 = 69%"]


def test_unit_written_once_and_years_written_last():
    text = (
        "Apple was approximately 91, 89, and 87 percent of sales in fiscal years 2026, 2025, "
        "and 2024, respectively."
    )
    assert pair_respectively(text) == [
        "fiscal 2026 = 91 percent; fiscal 2025 = 89 percent; fiscal 2024 = 87 percent"
    ]


def test_text_without_the_pattern_is_unchanged():
    assert with_reading_aid("Revenue fell 3.1% in 2026.") == "Revenue fell 3.1% in 2026."


def test_uneven_lists_are_left_alone():
    assert (
        pair_respectively("In 2026 and 2025, A, B and C were 1%, 2%, and 3%, respectively.") == []
    )
