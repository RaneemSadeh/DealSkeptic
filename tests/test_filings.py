from dealskeptic.companies import get_company
from dealskeptic.filings import read_html, split_filing

BOLD = '<span style="font-weight:700">'
HTML = f"""<html><head><meta http-equiv="Content-Type" content="text/html; charset=windows-1252">
</head><body>
<div><span>Cover page text that belongs to no section at all.</span></div>
<div>{BOLD}ITEM 7. MANAGEMENT’S DISCUSSION</span></div>
<div>{BOLD}Liquidity</span></div>
<div><span>Cash from operations fell sharply this year because inventory rose and</span></div>
<div><span>41</span></div><hr><div><span>Table of Contents</span></div>
<div><span>net income was lower than in the year before.</span></div>
<div><span>The table shows cash flows (in millions):</span></div>
<div><table>
<tr><td></td><td>2026</td><td>2025</td></tr>
<tr><td>Operating cash</td><td>$</td><td>549.9</td><td>$</td><td>1,300.8</td></tr>
<tr><td>Investing cash</td><td>(134.3</td><td>)</td><td>(234.0</td><td>)</td></tr>
</table></div>
<div>{BOLD}ITEM 8. FINANCIAL STATEMENTS</span></div>
<div>{BOLD}5. Inventory</span></div>
<div><span>Inventory is stated at the lower of cost or net realizable value.</span></div>
<div>{BOLD}ITEM 15. EXHIBITS</span></div>
<div><span>A long list of exhibits that nobody needs to search for red flags.</span></div>
</body></html>"""


def split(html: str = HTML):
    company = get_company("SWKS")
    return split_filing(html, company, company.latest)


def test_passages_keep_section_note_and_page():
    first, *_, last = split()
    assert first.section.startswith("Item 7.") and first.heading == "Liquidity"
    assert last.section.startswith("Item 8.") and last.heading == "Note 5. Inventory"
    assert first.id == "SWKS-2026-0001"
    assert last.page == 42


def test_sentence_cut_by_a_page_break_is_joined():
    assert "inventory rose and net income was lower" in split()[0].text


def test_table_stays_whole_with_its_caption():
    table = next(p for p in split() if p.kind == "table")
    assert table.text.startswith("The table shows cash flows (in millions):")
    assert "Operating cash | $549.9 | $1,300.8" in table.text
    assert "Investing cash | (134.3) | (234.0)" in table.text


def test_cover_and_exhibits_are_left_out():
    text = " ".join(p.text for p in split())
    assert "Cover page" not in text and "exhibits" not in text


def test_source_link_points_at_the_passage():
    assert "#:~:text=Cash%20from%20operations" in split()[0].source_url


def test_wrong_character_set_does_not_cut_the_report(tmp_path):
    """A saved page may declare one character set and hold another. Nothing may be lost."""
    path = tmp_path / "saved.html"
    path.write_bytes(HTML.encode("cp1252"))
    html = read_html(path)
    assert "charset" not in html
    assert len(split(html)) == len(split())
    assert "’" in html
