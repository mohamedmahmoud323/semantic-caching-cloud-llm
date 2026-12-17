import numpy as np
import pytest

from semcache.search import VectorIndex
from semcache.storage import SQLiteStore


def _add(store, key, namespace="run1", embedding=None):
    return store.add(
        namespace=namespace, scope="s", key=key, query=key, source_query_id=f"q-{key}",
        response=f"r-{key}", llm_model="m", input_tokens=3, output_tokens=4,
        embedding=embedding,
    )


def test_entries_survive_reopening(tmp_path):
    path = tmp_path / "cache.db"
    first = SQLiteStore(path)
    vector = np.array([0.6, 0.8], dtype=np.float32)
    entry_id = _add(first, "a", embedding=vector)
    first.close()

    second = SQLiteStore(path)
    entry = second.get(entry_id)
    second.close()
    assert entry.response == "r-a"
    np.testing.assert_array_equal(entry.embedding, vector)


def test_duplicate_key_keeps_first_and_namespaces_are_isolated(store):
    first = _add(store, "a")
    assert _add(store, "a") == first
    assert _add(store, "a", namespace="run2") != first
    store.clear("run1")
    assert store.get_by_key("run1", "s", "a") is None
    assert store.get_by_key("run2", "s", "a") is not None


def test_cosine_search_order_and_scores():
    index = VectorIndex(2)
    assert index.search([1, 0]) == []
    index.add([10, 20], [[5, 0], [3, 3]])  # normalised internally
    results = index.search([2, 0], k=5)
    assert [i for i, _ in results] == [10, 20]
    assert results[0][1] == pytest.approx(1.0)
    assert results[1][1] == pytest.approx(2 ** -0.5)


@pytest.mark.parametrize("bad", [[1, 2, 3], [0, 0], [float("nan"), 1]])
def test_invalid_vectors_are_rejected(bad):
    with pytest.raises(ValueError):
        VectorIndex(2).add([1], [bad])


def test_index_rebuilds_from_store(store, embedder):
    texts = ["alpha", "beta", "gamma"]
    for text, vector in zip(texts, embedder.encode(texts)):
        _add(store, text, embedding=vector)
    entries = store.entries("run1")
    index = VectorIndex(16)
    index.add([e.id for e in entries], np.stack([e.embedding for e in entries]))
    best_id, score = index.search(embedder.encode(["beta"])[0])[0]
    assert store.get(best_id).query == "beta"
    assert score == pytest.approx(1.0)
