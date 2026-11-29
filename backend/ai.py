import math
import os
from functools import lru_cache
from typing import Protocol
from urllib.parse import urlsplit

import httpx


class EmbeddingProvider(Protocol):
    def embed(self, texts: list[str]) -> list:
        ...


class Ollama:
    def embed(self, texts):
        endpoint = os.getenv("JOBPILOT_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        model = os.getenv("JOBPILOT_OLLAMA_MODEL", "embeddinggemma")
        if urlsplit(endpoint).hostname not in {"localhost", "127.0.0.1", "host.docker.internal"}:
            raise ValueError("Ollama requires a local endpoint")
        with httpx.Client(timeout=5, trust_env=False) as client:
            response = client.post(endpoint + "/api/embed", json={"model": model, "input": texts})
            return response.raise_for_status().json()["embeddings"]


class OpenAICompatible:
    def embed(self, texts):
        endpoint = os.getenv("JOBPILOT_EMBEDDING_URL", "").rstrip("/")
        key = os.getenv("JOBPILOT_EMBEDDING_KEY", "")
        model = os.getenv("JOBPILOT_EMBEDDING_MODEL", "")
        if urlsplit(endpoint).scheme != "https" or not model or not key:
            raise ValueError("Configure the HTTPS endpoint, model and credential")
        with httpx.Client(timeout=5, trust_env=False) as client:
            response = client.post(endpoint + "/embeddings", json={"model": model, "input": texts},
                                   headers={"Authorization": "Bearer " + key})
            data = sorted(response.raise_for_status().json()["data"], key=lambda item: item["index"])
            return [item["embedding"] for item in data]


def similarity(vectors):
    if not isinstance(vectors, list) or len(vectors) != 2:
        raise ValueError("Expected two embedding vectors")
    left, right = vectors
    if not isinstance(left, list) or not isinstance(right, list) or not 0 < len(left) == len(right) <= 8192:
        raise ValueError("Invalid embedding dimensions")
    if any(type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1e6
           for vector in vectors for value in vector):
        raise ValueError("Invalid embedding values")
    norm = math.hypot(*left) * math.hypot(*right)
    if not norm:
        raise ValueError("Empty embedding")
    return round(max(0.0, min(1.0, sum(x * y for x, y in zip(left, right)) / norm)), 3)


@lru_cache(maxsize=256)
def _similarity(provider, candidate, listing):
    embedder: EmbeddingProvider = Ollama() if provider == "ollama" else OpenAICompatible()
    return similarity(embedder.embed([candidate, listing]))


def semantic_similarity(job, profile, provider):
    if provider == "deterministic" or not job.description.strip() or not (profile.domains or profile.skills):
        return None
    candidate = ", ".join(profile.domains + profile.skills)[:2500]
    listing = ". ".join((job.title, job.description))[:3500]
    try:
        return _similarity(provider, candidate, listing)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError):
        return None
