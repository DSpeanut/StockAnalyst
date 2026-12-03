import pytest

from stockanalyst.ingestion.chunker import Chunk
from stockanalyst.ingestion.index import embed_and_store
from stockanalyst.storage.lancedb_store import ChunkStore

DIM = 4
ACC_A, ACC_B = "0000320193-26-000020", "0000789019-26-000011"


def chunk(accession, ticker, index, text, filed="2026-07-31", section_ids=("I-2",), has_table=False, form="10-Q"):
    return Chunk(f"{accession}:{index:04d}", accession, ticker, "Information Technology", form, filed, "2026-06-27",
                 section_ids[0], tuple(section_ids), "2", "MD&A", index, f"{ticker} | {form} | header", text,
                 len(text) // 4, has_table)


class FakeEmbedder:
    model, dimension = "fake-model", DIM

    def embed(self, texts):  # a one-hot vector per keyword, so nearest-neighbour is predictable
        words = ["revenue", "director", "supply", "dividend"]
        return [[1.0 if w in t.lower() else 0.0 for w in words] for t in texts]


@pytest.fixture
def store(tmp_path):
    return ChunkStore(tmp_path / "lance", "fake-model", DIM)


def fill(store):
    a = [chunk(ACC_A, "AAPL", 0, "Apple revenue grew in the quarter"),
         chunk(ACC_A, "AAPL", 1, "Supply chain risks remain", section_ids=("I-2", "I-3"), has_table=True)]
    b = [chunk(ACC_B, "MSFT", 0, "A director resigned from the board", filed="2026-11-04", form="8-K")]
    embed_and_store(store, FakeEmbedder(), ACC_A, a)
    embed_and_store(store, FakeEmbedder(), ACC_B, b)


def test_metadata_round_trips_with_types(store):
    fill(store)
    rows = store.table.search().where("chunk_id = '0000320193-26-000020:0001'").limit(5).to_arrow().to_pylist()
    row = rows[0]
    assert row["ticker"] == "AAPL" and row["sector"] == "Information Technology" and row["form"] == "10-Q"
    assert str(row["filed"]) == "2026-07-31" and str(row["period"]) == "2026-06-27"
    assert row["section_id"] == "I-2" and row["section_ids"] == ["I-2", "I-3"] and row["has_table"] is True
    assert row["embedding_model"] == "fake-model" and len(row["vector"]) == DIM
    assert row["header"].startswith("AAPL | 10-Q")


def test_replacing_a_filing_is_idempotent_and_embedded_accessions_lists_it(store):
    fill(store)
    fill(store)
    assert store.count() == 3 and store.count(ACC_A) == 2
    assert store.embedded_accessions() == {ACC_A, ACC_B}
    embed_and_store(store, FakeEmbedder(), ACC_A, [chunk(ACC_A, "AAPL", 0, "Only one chunk now")])
    assert store.count(ACC_A) == 1 and store.count() == 2


def test_filters_on_ticker_form_and_date(store):
    fill(store)
    q = store.table.search().where("ticker IN ('MSFT','GOOGL') AND filed >= date '2026-09-01'").limit(10).to_arrow()
    assert q["chunk_id"].to_pylist() == [f"{ACC_B}:0000"]
    assert store.table.count_rows("form = '10-Q' AND has_table = true") == 1


def test_vector_and_keyword_search(store):
    fill(store)
    nearest = store.table.search([0.0, 1.0, 0.0, 0.0]).limit(1).to_arrow()["chunk_id"].to_pylist()
    assert nearest == [f"{ACC_B}:0000"]
    store.create_indexes()
    hits = store.table.search("supply", query_type="fts").limit(3).to_arrow()["chunk_id"].to_pylist()
    assert hits == [f"{ACC_A}:0001"]


def test_reopening_with_another_model_or_dimension_is_refused(tmp_path, store):
    fill(store)
    with pytest.raises(ValueError, match="fake-model"):
        ChunkStore(tmp_path / "lance", "other-model", DIM)
    with pytest.raises(ValueError, match="4-dimensional"):
        ChunkStore(tmp_path / "lance", "fake-model", 8)
    assert ChunkStore(tmp_path / "lance", "fake-model", DIM).count() == 3


def test_bad_input_is_rejected(store):
    with pytest.raises(ValueError, match="Not an accession"):
        store.replace_filing("x' OR 1=1 --", [], [])
    with pytest.raises(ValueError, match="different filing"):
        store.replace_filing(ACC_B, [chunk(ACC_A, "AAPL", 0, "text")], [[0.0] * DIM])
    with pytest.raises(ValueError, match="dimensions"):
        store.replace_filing(ACC_A, [chunk(ACC_A, "AAPL", 0, "text")], [[0.0, 1.0]])
