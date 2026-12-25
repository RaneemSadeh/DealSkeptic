"""Turn an annual report (10-K HTML) into passages that can be searched and cited.

Rules: split by section, keep every table whole, and store where each passage came from.
"""

import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning
from pydantic import BaseModel

from .companies import Company, Filing

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

TARGET_CHARS = 1400
MAX_PARAGRAPH = 2200
BLOCK_TAGS = ["div", "p", "table", "hr", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6"]
ITEM = re.compile(r"^item\s*(\d{1,2}[abc]?)\s*[.:]?\s*(.*)$", re.I)
NOTE = re.compile(r"^(?:note\s+)?(\d{1,2})\s*[.:\-\u2013\u2014]\s*([A-Z].{2,120})$", re.I)
SKIP_SECTIONS = {"15", "16"}  # exhibit lists and signatures


class Passage(BaseModel):
    id: str
    company: str
    company_name: str
    fiscal_year: int
    section: str
    heading: str
    kind: str  # "text" or "table"
    page: int | None
    source_url: str
    text: str


@dataclass
class Block:
    kind: str  # "text", "table" or "break"
    text: str
    bold: bool = False


def read_html(path: Path) -> str:
    """Decode a saved filing.

    A page saved from a browser can declare one character set and contain another. If the
    declaration stays in place, the parser switches encoding half way and silently drops
    the rest of the report, so decode first and then remove the declaration.
    """
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    text = re.sub(r"<meta[^>]*charset[^>]*>", "", text, flags=re.I)
    return re.sub(r"^\s*<\?xml[^>]*\?>", "", text)


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u200b", "").replace("\xa0", " ")).strip()


def _is_bold(tag: Tag) -> bool:
    spans = [s for s in tag.find_all(["span", "b", "strong", "font"]) if clean(s.get_text())]
    if not spans:
        return False
    first = spans[0]
    style = (first.get("style") or "").replace(" ", "")
    return (
        first.name in {"b", "strong"} or "font-weight:700" in style or "font-weight:bold" in style
    )


def table_to_text(table: Tag) -> tuple[str, bool]:
    """Return the table as one line per row, and whether it really holds figures."""
    rows, numeric = [], 0
    for tr in table.find_all("tr"):
        cells: list[str] = []
        for td in tr.find_all(["td", "th"]):
            value = clean(td.get_text(" "))
            if not value:
                continue
            # Filings put "$", ")" and "%" in cells of their own: join them to the number.
            if cells and value in {")", "%", ")%", "%)"} or cells and cells[-1] in {"$", "($", "("}:
                cells[-1] += value
            else:
                cells.append(value)
        if cells:
            rows.append(" | ".join(cells))
            numeric += sum(bool(re.search(r"\d", c)) for c in cells[1:])
    return "\n".join(rows), numeric >= 3 and len(rows) >= 2


def to_blocks(html: str) -> list[Block]:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["script", "style", "ix:header", "head"]):
        tag.decompose()
    blocks: list[Block] = []

    def walk(node: Tag) -> None:
        for child in node.children:
            if not isinstance(child, Tag):
                continue
            if child.name == "table":
                text, has_figures = table_to_text(child)
                if text and has_figures:
                    blocks.append(Block("table", text))
                elif text:
                    blocks.append(Block("text", clean(text.replace(" | ", " ")), _is_bold(child)))
            elif child.name == "hr":
                blocks.append(Block("break", ""))
            elif child.find(BLOCK_TAGS):
                walk(child)
            else:
                text = clean(child.get_text())
                if text:
                    blocks.append(Block("text", text, _is_bold(child)))

    walk(soup.body or soup)
    return blocks


def _source_link(url: str, text: str) -> str:
    """Link that opens the filing and scrolls to the passage (browser text fragment)."""
    line = max(text.split("\n")[:3], key=len)
    words = [w for w in line.split("|")[0].split() if w][:8]
    return f"{url}#:~:text={quote(' '.join(words), safe='')}" if len(words) >= 3 else url


def split_filing(html: str, company: Company, filing: Filing) -> list[Passage]:
    passages: list[Passage] = []
    section = section_id = heading = ""
    page = 1
    buffer: list[str] = []
    buffer_page = 1
    after_break = False

    def add(kind: str, text: str, at: int) -> None:
        passages.append(
            Passage(
                id=f"{company.ticker}-{filing.fiscal_year}-{len(passages) + 1:04d}",
                company=company.ticker,
                company_name=company.name,
                fiscal_year=filing.fiscal_year,
                section=section,
                heading=heading,
                kind=kind,
                page=at,
                source_url=_source_link(filing.url, text),
                text=text,
            )
        )

    def flush() -> None:
        nonlocal buffer
        text = "\n".join(buffer).strip()
        buffer = []
        if len(text) >= 40:
            add("text", text, buffer_page)

    for block in to_blocks(html):
        if block.kind == "break":
            page += 1
            after_break = True
            continue
        text = block.text
        if text.lower() == "table of contents":
            continue
        if re.fullmatch(r"\d{1,3}", text):  # the printed page number
            page = int(text)
            continue

        item = ITEM.match(text) if block.kind == "text" and len(text) < 220 else None
        if item and block.bold:
            flush()
            section_id = item.group(1).upper()
            section = f"Item {section_id}. {item.group(2).strip(' .').capitalize()}".strip()
            heading = ""
            continue
        if not section_id or section_id in SKIP_SECTIONS:
            continue

        if block.kind == "table":
            caption = buffer[-1][-400:] if buffer else ""
            flush()
            add("table", f"{caption}\n{text}".strip(), page)
            after_break = False
            continue

        # Some filings never print an "Item 8" heading: the statements themselves start it.
        starts_statements = re.search(r"consolidated balance sheets?|^1\. the company", text, re.I)
        if section_id == "7A" and block.bold and starts_statements:
            flush()
            section_id, section, heading = "8", "Item 8. Financial statements", ""

        # A paragraph cut in two by a page break is one paragraph.
        if after_break and buffer and text[0].islower():
            buffer[-1] = f"{buffer[-1]} {text}"
            after_break = False
            continue
        after_break = False

        note = NOTE.match(text) if section_id == "8" and block.bold and len(text) < 140 else None
        if note:
            flush()
            heading = f"Note {note.group(1)}. {note.group(2).strip(' .')}"
            continue
        if block.bold and len(text) < 160 and not heading.startswith("Note "):
            flush()
            heading = text
            continue

        if buffer and sum(map(len, buffer)) + len(text) > TARGET_CHARS:
            flush()
        if not buffer:
            buffer_page = page
        if len(text) > MAX_PARAGRAPH:  # split very long paragraphs between sentences
            part = ""
            for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z(\u2022])", text):
                if part and len(part) + len(sentence) > TARGET_CHARS:
                    buffer.append(part)
                    flush()
                    buffer_page = page
                    part = ""
                part = f"{part} {sentence}".strip()
            buffer.append(part)
        else:
            buffer.append(text)
    flush()
    return passages


def find_file(folder: Path, stem: str) -> Path | None:
    return next((p for p in (folder / f"{stem}.htm", folder / f"{stem}.html") if p.exists()), None)
