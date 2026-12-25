"""Shared fakes, so the tests need no network, no model download and no API key."""

import hashlib
import math
import re

import pytest
from qdrant_client import QdrantClient

from dealskeptic import store as store_module
from dealskeptic.filings import Passage
from dealskeptic.store import Store


def _bag(text: str) -> dict[int, float]:
    counts: dict[int, float] = {}
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        key = int(hashlib.md5(word.encode()).hexdigest()[:6], 16)
        counts[key] = counts.get(key, 0) + 1
    return counts


def fake_vector(text: str, size: int = 64) -> list[float]:
    vector = [1e-3] * size
    for key, count in _bag(text).items():
        vector[key % size] += count
    norm = math.sqrt(sum(v * v for v in vector))
    return [v / norm for v in vector]


class _Array(list):
    def tolist(self):
        return list(self)


class _Sparse:
    def __init__(self, text: str):
        bag = _bag(text)
        self.indices, self.values = _Array(bag), _Array(bag.values())


class FakeDense:
    def embed(self, texts, batch_size=8):
        return iter(_Array(fake_vector(t)) for t in texts)

    query_embed = lambda self, text: iter([_Array(fake_vector(text))])  # noqa: E731


class FakeSparse:
    def embed(self, texts):
        return iter(_Sparse(t) for t in texts)

    query_embed = lambda self, text: iter([_Sparse(text)])  # noqa: E731


def passage(company: str, year: int, number: int, text: str, section="Item 7. MD&A") -> Passage:
    return Passage(
        id=f"{company}-{year}-{number:04d}",
        company=company,
        company_name=company.title(),
        fiscal_year=year,
        section=section,
        heading="",
        kind="text",
        page=number,
        source_url="https://www.sec.gov/Archives/test.htm",
        text=text,
    )


@pytest.fixture
def fake_models(monkeypatch):
    monkeypatch.setattr(store_module, "dense_model", lambda: FakeDense())
    monkeypatch.setattr(store_module, "sparse_model", lambda: FakeSparse())
    monkeypatch.setattr(store_module, "embed", lambda texts: [fake_vector(t) for t in texts])
    monkeypatch.setattr(store_module, "embed_now", lambda texts: [fake_vector(t) for t in texts])


PASSAGES = [
    passage("SWKS", 2026, 1, "Apple accounted for 61%, 67%, and 69% of net revenue."),
    passage(
        "SWKS",
        2026,
        2,
        "(in millions) | 2026 | 2025\nNet cash provided by operating activities | 549.9 | 1,300.8",
    ),
    passage("SWKS", 2025, 3, "Apple accounted for 67% of net revenue in fiscal 2025."),
    passage("CRUS", 2026, 1, "Apple represented approximately 91 percent of net sales."),
    passage("QRVO", 2026, 1, "Apple accounted for approximately 50% of total revenue."),
]


@pytest.fixture
def small_store(fake_models):
    store = Store(QdrantClient(":memory:"), "test")
    store.rebuild(PASSAGES)
    yield store
    store.close()
