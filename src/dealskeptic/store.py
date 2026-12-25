"""The search database: meaning (dense) and exact words (sparse), always for one company."""

import hashlib
import uuid
from functools import lru_cache

import numpy as np
from fastembed import SparseTextEmbedding, TextEmbedding
from qdrant_client import QdrantClient, models

from .companies import load_companies
from .config import get_settings
from .filings import Passage, find_file, read_html, split_filing

DENSE_MODEL = "BAAI/bge-small-en-v1.5"
SPARSE_MODEL = "Qdrant/bm25"


@lru_cache
def dense_model() -> TextEmbedding:
    return TextEmbedding(DENSE_MODEL, cache_dir=str(get_settings().models_dir))


@lru_cache
def sparse_model() -> SparseTextEmbedding:
    return SparseTextEmbedding(SPARSE_MODEL, cache_dir=str(get_settings().models_dir))


def embed(texts: list[str]) -> list[list[float]]:
    """Embed texts, reusing vectors computed before.

    Texts are sorted by length and sent in small batches: every batch is padded to its
    longest text, so mixing short and long passages wastes most of the work.
    """
    cache_file = get_settings().data_dir / "passages" / "embeddings.npz"
    keys = [hashlib.sha1(f"{DENSE_MODEL}\n{t}".encode()).hexdigest() for t in texts]
    cache: dict[str, np.ndarray] = {}
    if cache_file.exists():
        with np.load(cache_file) as saved:
            cache = dict(zip(saved["keys"].tolist(), saved["vectors"], strict=True))
    missing = sorted(
        {k: t for k, t in zip(keys, texts, strict=True) if k not in cache}.items(),
        key=lambda item: len(item[1]),
    )
    if missing:
        vectors = dense_model().embed([t for _, t in missing], batch_size=8)
        cache.update(zip([k for k, _ in missing], vectors, strict=True))
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        np.savez(cache_file, keys=np.array(list(cache)), vectors=np.stack(list(cache.values())))
    return [cache[k].tolist() for k in keys]


def embed_now(texts: list[str]) -> list[list[float]]:
    """Embed a few short texts without touching the saved vectors."""
    return [v.tolist() for v in dense_model().embed(texts, batch_size=8)]


def searchable_text(p: Passage) -> str:
    """What gets embedded: the passage plus where it sits in the report."""
    return f"{p.company_name} fiscal {p.fiscal_year}. {p.section}. {p.heading}\n{p.text}"


class Store:
    def __init__(self, client: QdrantClient | None = None, collection: str | None = None):
        settings = get_settings()
        self.collection = collection or settings.collection
        if client:
            self.client = client
        elif settings.qdrant_url:
            self.client = QdrantClient(
                url=settings.qdrant_url, api_key=settings.qdrant_api_key or None, timeout=60
            )
        else:
            self.client = QdrantClient(path=str(settings.data_dir / "qdrant"))

    def close(self) -> None:
        self.client.close()

    def rebuild(self, passages: list[Passage]) -> int:
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        texts = [searchable_text(p) for p in passages]
        dense = embed(texts)
        self.client.create_collection(
            self.collection,
            vectors_config={
                "dense": models.VectorParams(size=len(dense[0]), distance=models.Distance.COSINE)
            },
            sparse_vectors_config={
                "sparse": models.SparseVectorParams(modifier=models.Modifier.IDF)
            },
        )
        if get_settings().qdrant_url:  # the embedded database has no payload indexes
            for field, kind in (("company", "keyword"), ("fiscal_year", "integer")):
                self.client.create_payload_index(self.collection, field, field_schema=kind)
        sparse = list(sparse_model().embed(texts))
        points = [
            models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, p.id)),
                vector={
                    "dense": d,
                    "sparse": models.SparseVector(
                        indices=s.indices.tolist(), values=s.values.tolist()
                    ),
                },
                payload=p.model_dump(),
            )
            for p, d, s in zip(passages, dense, sparse, strict=True)
        ]
        for i in range(0, len(points), 128):
            self.client.upsert(self.collection, points[i : i + 128], wait=True)
        return len(points)

    def search(
        self, company: str, question: str, limit: int = 5, fiscal_year: int | None = None
    ) -> list[Passage]:
        """Search one company's reports. The company filter is applied to every query."""
        must = [
            models.FieldCondition(key="company", match=models.MatchValue(value=company.upper()))
        ]
        if fiscal_year:
            must.append(
                models.FieldCondition(key="fiscal_year", match=models.MatchValue(value=fiscal_year))
            )
        only = models.Filter(must=must)
        words = next(iter(sparse_model().query_embed(question)))
        hits = self.client.query_points(
            self.collection,
            prefetch=[
                models.Prefetch(
                    query=next(iter(dense_model().query_embed(question))).tolist(),
                    using="dense",
                    filter=only,
                    limit=limit * 4,
                ),
                models.Prefetch(
                    query=models.SparseVector(
                        indices=words.indices.tolist(), values=words.values.tolist()
                    ),
                    using="sparse",
                    filter=only,
                    limit=limit * 4,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=only,
            limit=limit,
        ).points
        return [Passage(**h.payload) for h in hits]

    def get(self, passage_id: str) -> Passage | None:
        found = self.client.retrieve(
            self.collection, [str(uuid.uuid5(uuid.NAMESPACE_URL, passage_id))]
        )
        return Passage(**found[0].payload) if found else None

    def count(self, company: str, fiscal_year: int) -> int:
        return self.client.count(
            self.collection,
            count_filter=models.Filter(
                must=[
                    models.FieldCondition(key="company", match=models.MatchValue(value=company)),
                    models.FieldCondition(
                        key="fiscal_year", match=models.MatchValue(value=fiscal_year)
                    ),
                ]
            ),
        ).count


def read_all_passages(refresh: bool = False) -> list[Passage]:
    """Split every report, or load the split saved last time."""
    data = get_settings().data_dir
    (data / "passages").mkdir(parents=True, exist_ok=True)
    passages: list[Passage] = []
    for company in load_companies().values():
        for filing in company.filings:
            saved = data / "passages" / f"{filing.file}.jsonl"
            if saved.exists() and not refresh:
                lines = saved.read_text(encoding="utf-8").splitlines()
                passages += [Passage.model_validate_json(line) for line in lines]
                continue
            path = find_file(data / "filings", filing.file)
            if not path:
                raise FileNotFoundError(f"{filing.file} is missing. Run: dealskeptic fetch")
            split = split_filing(read_html(path), company, filing)
            saved.write_text("".join(p.model_dump_json() + "\n" for p in split), encoding="utf-8")
            passages += split
    return passages
