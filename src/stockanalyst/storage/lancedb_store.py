"""LanceDB implementation of the chunk index: one `chunks` table holding the vector plus every chunk's metadata.

Metadata columns are typed so retrieval can filter on them (`ticker IN (...) AND filed >= date '2026-09-01'`).
The table also records which embedding model built each row; opening it with another model or dimension is an
error, because vectors from different models cannot be compared. Ingestion is the single writer. A filing's rows
are replaced as a unit, so re-running is idempotent. A full-text index over header and text supports keyword and
hybrid search; at ~30k rows the vector search is an exact scan, so no ANN index is needed yet.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import lancedb
import pyarrow as pa

from stockanalyst.ingestion.chunker import Chunk

TABLE = "chunks"
_ACCESSION = re.compile(r"^\d{10}-\d{2}-\d{6}$")


def _schema(dimension: int) -> pa.Schema:
    return pa.schema([
        ("chunk_id", pa.string()), ("accession", pa.string()), ("ticker", pa.string()), ("sector", pa.string()),
        ("form", pa.string()), ("filed", pa.date32()), ("period", pa.date32()),
        ("section_id", pa.string()), ("section_ids", pa.list_(pa.string())), ("item_code", pa.string()),
        ("title", pa.string()), ("chunk_index", pa.int32()), ("header", pa.string()), ("text", pa.string()),
        ("token_count", pa.int32()), ("has_table", pa.bool_()), ("embedding_model", pa.string()),
        ("vector", pa.list_(pa.float32(), dimension)),
    ])


def _date(value: str) -> date | None:
    return date.fromisoformat(value) if value else None


class ChunkStore:
    def __init__(self, path: Path, model: str, dimension: int):
        Path(path).mkdir(parents=True, exist_ok=True)
        self.model, self.dimension = model, dimension
        db = lancedb.connect(str(path))
        if TABLE in db.table_names():
            self.table = db.open_table(TABLE)
            self._check_compatible()
        else:
            self.table = db.create_table(TABLE, schema=_schema(dimension))

    def _check_compatible(self) -> None:
        built = self.table.schema.field("vector").type.list_size
        if built != self.dimension:
            raise ValueError(f"The index holds {built}-dimensional vectors but {self.dimension} was requested; "
                             "use a new index path (vectors from different models cannot be mixed).")
        if self.table.count_rows():
            first = self.table.search().select(["embedding_model"]).limit(1).to_arrow()["embedding_model"][0].as_py()
            if first != self.model:
                raise ValueError(f"The index was built with {first!r}, not {self.model!r}; "
                                 "use a new index path to switch models.")

    @staticmethod
    def _check_accession(accession: str) -> str:
        if not _ACCESSION.match(accession):  # it is interpolated into a filter, so only accept the real format
            raise ValueError(f"Not an accession number: {accession!r}")
        return accession

    def count(self, accession: str | None = None) -> int:
        if accession is None:
            return self.table.count_rows()
        return self.table.count_rows(f"accession = '{self._check_accession(accession)}'")

    def embedded_accessions(self) -> set[str]:
        if not self.table.count_rows():
            return set()
        rows = self.table.search().select(["accession"]).limit(self.table.count_rows()).to_arrow()
        return set(rows["accession"].to_pylist())

    def replace_filing(self, accession: str, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        """Swap in all of one filing's chunks. `vectors[i]` embeds `chunks[i]`."""
        self._check_accession(accession)
        if len(chunks) != len(vectors):
            raise ValueError(f"{len(chunks)} chunks but {len(vectors)} vectors")
        if any(len(v) != self.dimension for v in vectors):
            raise ValueError(f"Every vector must have {self.dimension} dimensions")
        if any(c.accession != accession for c in chunks):
            raise ValueError("Chunk belongs to a different filing")
        self.table.delete(f"accession = '{accession}'")
        if not chunks:
            return
        self.table.add(pa.table({
            "chunk_id": [c.chunk_id for c in chunks], "accession": [c.accession for c in chunks],
            "ticker": [c.ticker for c in chunks], "sector": [c.sector for c in chunks],
            "form": [c.form for c in chunks], "filed": [_date(c.filed) for c in chunks],
            "period": [_date(c.period) for c in chunks], "section_id": [c.section_id for c in chunks],
            "section_ids": [list(c.section_ids) for c in chunks], "item_code": [c.item_code for c in chunks],
            "title": [c.title for c in chunks], "chunk_index": [c.index for c in chunks],
            "header": [c.header for c in chunks], "text": [c.text for c in chunks],
            "token_count": [c.token_count for c in chunks], "has_table": [c.has_table for c in chunks],
            "embedding_model": [self.model] * len(chunks), "vector": vectors,
        }, schema=_schema(self.dimension)))

    def create_indexes(self) -> None:
        """(Re)build the full-text index. Call after a batch of writes."""
        try:
            self.table.create_fts_index(["header", "text"], replace=True)
        except Exception:  # older builds index one column only
            self.table.create_fts_index("text", replace=True)
