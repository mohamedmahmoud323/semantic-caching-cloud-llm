"""The real pinned embedding model. Skipped where it has not been downloaded.

Sentences are written for these tests; none comes from the dataset's test split.
"""

import numpy as np
import pytest

from service_support import fake_service, running
from conftest import FakeLLM
from semcache.cache import SemanticCache
from semcache.config import Settings
from semcache.embeddings import SentenceTransformerEmbedder
from semcache.fingerprint import config_fingerprint
from semcache.pipeline import handle_query
from semcache.search import VectorIndex
from semcache.storage import SQLiteStore

BASE = "How can I learn the Python programming language?"
PARAPHRASE = "What is the best way to learn Python programming?"
HARD_NEGATIVE = "How can I learn the Java programming language?"
UNRELATED = "Which vegetables grow well in a small balcony garden?"

_settings = Settings()
_folder = _settings.model_cache_dir / f"models--{_settings.embedding_model.replace('/', '--')}"

pytestmark = [
    pytest.mark.real_model,
    pytest.mark.skipif(
        not (_folder / "snapshots" / _settings.embedding_revision).exists(),
        reason="embedding model not downloaded (scripts/download_model.py)",
    ),
]


@pytest.fixture(scope="module")
def model():
    embedder = SentenceTransformerEmbedder(
        _settings.embedding_model, _settings.embedding_revision,
        cache_dir=_settings.model_cache_dir, local_files_only=True,
    )
    embedder.load()
    return embedder


def test_dimension_dtype_and_normalisation(model):
    vectors = model.encode([BASE, UNRELATED])
    assert vectors.shape == (2, 384) and vectors.dtype == np.float32
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)
    assert next(model.load().parameters()).dtype.__str__() == "torch.float32"


def test_embeddings_repeat_and_do_not_depend_on_batching(model):
    single = model.encode([BASE])[0]
    np.testing.assert_array_equal(single, model.encode([BASE])[0])
    batched = model.encode([UNRELATED * 3, BASE])[1]  # padded next to a longer text
    np.testing.assert_allclose(single, batched, atol=1e-5)


def test_paraphrase_scores_above_hard_negative_and_unrelated(model):
    base, *others = model.encode([BASE, PARAPHRASE, HARD_NEGATIVE, UNRELATED])
    paraphrase, hard, unrelated = (float(base @ v) for v in others)
    print(f"paraphrase={paraphrase:.3f} hard_negative={hard:.3f} unrelated={unrelated:.3f}")
    assert paraphrase > hard > unrelated


def test_faiss_retrieves_the_paraphrase(model):
    index = VectorIndex(384)
    index.add([1, 2, 3], model.encode([PARAPHRASE, HARD_NEGATIVE, UNRELATED]))
    assert index.search(model.encode([BASE])[0])[0][0] == 1


def test_semantic_cache_persists_with_real_embeddings(tmp_path, model):
    llm = FakeLLM()  # test double: only the embeddings are real here
    for attempt, query in enumerate([BASE, PARAPHRASE, UNRELATED]):
        store = SQLiteStore(tmp_path / "c.db")  # reopened each time
        cache = SemanticCache(store, model, 0.85, "ns", config_fingerprint(llm, model))
        record = handle_query(query, str(attempt), "run", cache, llm).record
        store.close()
        assert record.cache_hit == (query == PARAPHRASE), record.similarity


def test_service_serves_real_semantic_retrieval(tmp_path, model):
    with running(fake_service(tmp_path, FakeLLM(), embedder=model)) as service:
        def ask(query):
            return service.query(query, "semantic_fixed")

        first, second, third = ask(BASE), ask(PARAPHRASE), ask(UNRELATED)
    assert [first["cache_hit"], second["cache_hit"], third["cache_hit"]] == [False, True, False]
    assert second["matched_question"] == BASE
    assert 0.80 <= second["similarity"] < 1.0
