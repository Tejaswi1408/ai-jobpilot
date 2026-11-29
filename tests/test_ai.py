import pytest

from backend.ai import semantic_similarity, similarity
from backend.matching import Listing, Profile


@pytest.mark.parametrize("vectors", [[], [[1], [1, 2]], [[0], [1]], [[float("nan")], [1]], [["1"], [1]]])
def test_reject_malformed_model_output(vectors):
    with pytest.raises(ValueError):
        similarity(vectors)


def test_optional_semantic_fallback(monkeypatch):
    job = Listing(url="https://example.com", description="DICOM workstation")
    profile = Profile()
    monkeypatch.setattr("backend.ai.Ollama.embed", lambda self, texts: [[0], [1]])
    assert semantic_similarity(job, profile, "ollama") is None
    monkeypatch.setattr("backend.ai.Ollama.embed", lambda self, texts: [[1], [1]])
    assert semantic_similarity(job, profile, "ollama") == 1
