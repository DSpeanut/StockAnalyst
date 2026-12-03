import json

import httpx
import pytest
from tenacity import wait_none

from stockanalyst.ingestion.embedder import OpenAIEmbedder, batches


def make(handler, **kwargs):
    return OpenAIEmbedder(dimension=3, api_key="sk-test", transport=httpx.MockTransport(handler), **kwargs)


def reply(request: httpx.Request, shuffle: bool = False) -> httpx.Response:
    texts = json.loads(request.content)["input"]
    data = [{"index": i, "embedding": [float(len(t)), 0.0, float(i)]} for i, t in enumerate(texts)]
    return httpx.Response(200, json={"data": data[::-1] if shuffle else data, "usage": {"total_tokens": 10 * len(texts)}})


def test_request_shape_key_and_dimensions():
    seen = []

    def handler(request):
        seen.append(request)
        return reply(request)

    vectors = make(handler).embed(["abc", "de"])
    assert vectors == [[3.0, 0.0, 0.0], [2.0, 0.0, 1.0]]
    body = json.loads(seen[0].content)
    assert body == {"model": "text-embedding-3-small", "input": ["abc", "de"], "encoding_format": "float", "dimensions": 3}
    assert seen[0].headers["authorization"] == "Bearer sk-test"


def test_batches_by_count_and_order_survives_a_shuffled_reply():
    calls = []

    def handler(request):
        calls.append(len(json.loads(request.content)["input"]))
        return reply(request, shuffle=True)

    embedder = make(handler, batch_size=2)
    vectors = embedder.embed(["a", "bb", "ccc", "dddd", "eeeee"])
    assert calls == [2, 2, 1]
    assert [v[0] for v in vectors] == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert embedder.tokens_used == 50


def test_batches_also_split_on_total_characters():
    out = list(batches(["x" * 60, "y" * 60, "z" * 60], max_items=10, max_chars=100))
    assert [len(b) for b in out] == [1, 1, 1]
    assert list(batches([], 10)) == []


def test_retries_a_rate_limit_then_succeeds(monkeypatch):
    monkeypatch.setattr(OpenAIEmbedder._post.retry, "wait", wait_none())
    attempts = []

    def handler(request):
        attempts.append(1)
        return httpx.Response(429) if len(attempts) < 3 else reply(request)

    assert make(handler).embed(["abc"]) == [[3.0, 0.0, 0.0]]
    assert len(attempts) == 3


def test_a_rejected_key_is_not_retried():
    attempts = []

    def handler(request):
        attempts.append(1)
        return httpx.Response(401)

    with pytest.raises(httpx.HTTPStatusError):
        make(handler).embed(["abc"])
    assert len(attempts) == 1


def test_missing_key_wrong_dimension_and_empty_text(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        OpenAIEmbedder()
    wrong = OpenAIEmbedder(dimension=5, api_key="sk-test", transport=httpx.MockTransport(reply))
    with pytest.raises(ValueError, match="dimension 5"):
        wrong.embed(["abc"])
    with pytest.raises(ValueError, match="empty"):
        make(reply).embed(["abc", "  "])
