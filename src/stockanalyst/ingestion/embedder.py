"""Embedders: texts -> vectors behind a small interface, so the model can change without touching the pipeline.

OpenAIEmbedder calls the embeddings REST API through httpx (no SDK). The key comes from the OPENAI_API_KEY
environment variable (or the project's .env) and is never logged or stored. `tokens_used` adds up the token counts
the API reports, which is what the run is billed on.
"""
from __future__ import annotations

import os
from typing import Protocol

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

OPENAI_URL = "https://api.openai.com/v1/embeddings"
MAX_BATCH_CHARS = 400_000  # keeps one request well under the API's per-request token limit


class Embedder(Protocol):
    model: str
    dimension: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def _retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (429, 500, 502, 503, 504)
    return isinstance(exc, httpx.TransportError)


def batches(texts: list[str], max_items: int, max_chars: int = MAX_BATCH_CHARS):
    """Consecutive slices of `texts`, each with at most max_items texts and max_chars characters."""
    start, chars = 0, 0
    for i, text in enumerate(texts):
        if i > start and (i - start >= max_items or chars + len(text) > max_chars):
            yield texts[start:i]
            start, chars = i, 0
        chars += len(text)
    if start < len(texts):
        yield texts[start:]


class OpenAIEmbedder:
    def __init__(self, model: str = "text-embedding-3-small", dimension: int = 1536, api_key: str | None = None,
                 batch_size: int = 128, timeout: float = 60.0, transport: httpx.BaseTransport | None = None):
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ValueError("Set OPENAI_API_KEY (environment variable or .env) to use the OpenAI embedder.")
        self.model, self.dimension, self.batch_size = model, dimension, batch_size
        self.tokens_used = 0
        self._http = httpx.Client(headers={"Authorization": f"Bearer {key}"}, timeout=timeout, transport=transport)

    @retry(retry=retry_if_exception(_retryable), stop=stop_after_attempt(8),
           wait=wait_exponential(multiplier=2, min=2, max=60), reraise=True)
    def _post(self, payload: dict) -> dict:
        resp = self._http.post(OPENAI_URL, json=payload)
        resp.raise_for_status()
        return resp.json()

    def embed(self, texts: list[str]) -> list[list[float]]:
        if any(not t.strip() for t in texts):
            raise ValueError("Cannot embed an empty text.")
        vectors: list[list[float]] = []
        for batch in batches(texts, self.batch_size):
            payload = {"model": self.model, "input": batch, "encoding_format": "float"}
            if self.model.startswith("text-embedding-3"):
                payload["dimensions"] = self.dimension
            body = self._post(payload)
            data = sorted(body["data"], key=lambda d: d["index"])
            if len(data) != len(batch) or any(len(d["embedding"]) != self.dimension for d in data):
                raise ValueError(f"Unexpected embedding response: {len(data)} vectors for {len(batch)} texts, "
                                 f"expected dimension {self.dimension}.")
            self.tokens_used += body.get("usage", {}).get("total_tokens", 0)
            vectors += [d["embedding"] for d in data]
        return vectors
