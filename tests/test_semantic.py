"""Semantic cache behaviour with hand-chosen vectors (development tests only)."""

import sqlite3

import numpy as np
import pytest

from conftest import FakeLLM, TableEmbedder
from semcache.cache import ExactMatchCache, SemanticCache
from semcache.fingerprint import config_fingerprint
from semcache.llm.base import LLMResponse
from semcache.pipeline import handle_query
from semcache.storage.sqlite_store import SchemaMismatch, SQLiteStore

TABLE = {
    "a": [1, 0],
    "near a": [0.9, 0.1],
    "half a": [1, 1],
    "other": [0, 1],
}


def _cache(store, llm, threshold=0.9, namespace="ns", embedder=None):
    embedder = embedder or TableEmbedder(TABLE)
    return SemanticCache(
        store, embedder, threshold, namespace, config_fingerprint(llm, embedder)
    )


def _ask(cache, llm, query, context="", query_id=None):
    return handle_query(query, query_id or query, "run", cache, llm, context)


def test_miss_then_hit_reports_scores_and_embeds_once(store, fake_llm):
    embedder = TableEmbedder(TABLE)
    cache = _cache(store, fake_llm, embedder=embedder)
    first = _ask(cache, fake_llm, "a")
    assert not first.record.cache_hit and first.record.similarity is None
    assert embedder.calls == 1  # the miss stored the lookup's vector

    second = _ask(cache, fake_llm, "near a")
    assert second.record.cache_hit
    assert second.answer == first.answer
    assert second.record.matched_query_id == "a"
    assert second.record.similarity == pytest.approx(0.9 / np.hypot(0.9, 0.1), abs=1e-6)

    third = _ask(cache, fake_llm, "other")
    assert not third.record.cache_hit
    assert third.record.similarity < 0.9  # best score is reported on a miss too
    assert len(fake_llm.calls) == 2


def test_threshold_boundary_is_inclusive(store, fake_llm):
    cache = _cache(store, fake_llm)
    _ask(cache, fake_llm, "a")
    score = cache.lookup("half a").similarity
    assert score == pytest.approx(2 ** -0.5, abs=1e-6)

    cache.threshold = score
    assert cache.lookup("half a").hit
    cache.threshold = float(np.nextafter(score, 1.0))
    assert not cache.lookup("half a").hit


@pytest.mark.parametrize("threshold", [-1.01, 1.01])
def test_threshold_outside_cosine_range_is_rejected(store, fake_llm, threshold):
    with pytest.raises(ValueError):
        _cache(store, fake_llm, threshold=threshold)


def test_entries_and_index_survive_a_restart(tmp_path, fake_llm):
    path = tmp_path / "c.db"
    store = SQLiteStore(path)
    _ask(_cache(store, fake_llm), fake_llm, "a")
    store.close()

    store = SQLiteStore(path)
    result = _ask(_cache(store, fake_llm), fake_llm, "near a")
    store.close()
    assert result.record.cache_hit and len(fake_llm.calls) == 1


@pytest.mark.parametrize("attribute, value", [
    ("model_id", "another-model"),
    ("temperature", 0.7),
    ("max_tokens", 5),
    ("endpoint", "https://elsewhere"),
    ("name", "another-provider"),
])
def test_no_reuse_across_llm_configurations(store, attribute, value):
    old = FakeLLM()
    _ask(_cache(store, old), old, "a")
    new = FakeLLM()
    setattr(new, attribute, value)
    assert not _ask(_cache(store, new), new, "a").record.cache_hit
    assert len(new.calls) == 1


def test_no_reuse_across_embedding_models_prompts_or_contexts(store, fake_llm, monkeypatch):
    cache = _cache(store, fake_llm)
    _ask(cache, fake_llm, "a", context="policy A")
    assert not _ask(cache, fake_llm, "a", context="policy B").record.cache_hit
    assert not _ask(cache, fake_llm, "a").record.cache_hit
    assert _ask(cache, fake_llm, "a", context="policy A").record.cache_hit

    other = TableEmbedder(TABLE)
    other.revision = "new-revision"
    assert not _cache(store, fake_llm, embedder=other).lookup("a", "policy A").hit

    import semcache.fingerprint as fingerprint
    monkeypatch.setattr(fingerprint, "PROMPT_HASH", "a-different-system-prompt")
    assert config_fingerprint(fake_llm, TableEmbedder(TABLE)) != cache.fingerprint


def test_cache_built_for_another_model_is_refused(store, fake_llm):
    cache = _cache(store, fake_llm)
    other = FakeLLM()
    other.model_id = "another-model"
    with pytest.raises(ValueError, match="different model"):
        _ask(cache, other, "a")


def test_invalidation(store, fake_llm):
    cache = _cache(store, fake_llm)
    _ask(cache, fake_llm, "a")
    _ask(cache, fake_llm, "other")
    cache.invalidate_entry(cache.lookup("a").entry.id)
    assert not cache.lookup("a").hit
    assert cache.lookup("other").hit
    cache.invalidate()
    assert not cache.lookup("other").hit
    assert store.entries("ns") == []


def test_row_deleted_behind_the_index_is_a_miss(store, fake_llm):
    cache = _cache(store, fake_llm)
    _ask(cache, fake_llm, "a")
    store.clear("ns")
    lookup = cache.lookup("a")
    assert not lookup.hit and lookup.similarity is None


def test_empty_answers_are_not_cached(store, fake_llm):
    for cache in (
        _cache(store, fake_llm),
        ExactMatchCache(store, "exact", config_fingerprint(fake_llm)),
    ):
        lookup = cache.lookup("a")
        cache.store("a", "1", LLMResponse("  ", 1, 0, 1.0, "fake-model", "fake"), lookup)
        assert not cache.lookup("a").hit


@pytest.mark.parametrize("query, context", [
    ("", ""), ("   ", ""), ("x" * 4001, ""), (None, ""), ("ok", "x" * 20001),
])
def test_invalid_input_never_reaches_the_llm(store, fake_llm, query, context):
    with pytest.raises(ValueError):
        handle_query(query, "1", "run", _cache(store, fake_llm), fake_llm, context)
    assert fake_llm.calls == []


def test_old_schema_with_data_is_refused(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE entries (id INTEGER)")
    db.execute("INSERT INTO entries VALUES (1)")
    db.commit()
    db.close()
    with pytest.raises(SchemaMismatch):
        SQLiteStore(path)

    db = sqlite3.connect(path)
    db.execute("DELETE FROM entries")
    db.commit()
    db.close()
    SQLiteStore(path).close()  # an empty old table is simply replaced
