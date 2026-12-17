"""The real local model and the real embedding model through the real service.

Skipped unless asked for:  RUN_REAL_OLLAMA=1 python -m pytest tests/test_real_ollama.py -v
Needs Ollama running with the model, and the Granite files. Uses a temporary database.
"""

import os

import pytest

from semcache.config import PROJECT_ROOT
from semcache.llm import LLMError
from semcache.service import CacheService
from service_support import app_settings, running, stored

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_REAL_OLLAMA") != "1", reason="set RUN_REAL_OLLAMA=1"
)

MODEL = "qwen3:4b-instruct"
QUESTION = "How can I learn the Python programming language?"
PARAPHRASE = "What is the best way to learn Python programming?"
UNRELATED = "Why is the sky blue during the day?"


def make_service(folder, **overrides):
    values = {
        "llm_provider": "openai_compatible", "llm_model": MODEL,
        "llm_base_url": "http://127.0.0.1:11434/v1",
        "model_cache_dir": PROJECT_ROOT / "models" / "hf",
        "calibration_path": PROJECT_ROOT / "docs" / "calibration" / "calibration.json",
    } | overrides
    return CacheService(app_settings(folder, **values))


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    return tmp_path_factory.mktemp("ollama")


@pytest.fixture(scope="module")
def client(folder):
    with running(make_service(folder)) as service:
        status = service.status()
        assert status["llm"]["ready"], status["llm"]["detail"]
        assert status["embedding"]["loaded"], status["embedding"]["detail"]
        yield service


def ask(service, query, approach, context=""):
    return service.query(query, approach, context)


def assert_generated(body):
    assert body["source"] == "llm" and body["answer"].strip()
    assert "<think>" not in body["answer"]
    assert body["tokens"]["input"] > 0 and body["tokens"]["output"] > 0
    assert body["latency_ms"]["llm"] > 0
    assert body["test_double"] is False and body["cost_usd"] is None


def assert_reused(body, original):
    assert body["source"] == "cache" and body["latency_ms"]["llm"] is None
    assert body["answer"] == original["answer"]
    assert body["tokens"]["input"] == body["tokens"]["output"] == 0


def test_no_caching_always_generates(client):
    assert_generated(ask(client, QUESTION, "no_cache"))
    assert_generated(ask(client, QUESTION, "no_cache"))


def test_exact_match(client):
    first = ask(client, QUESTION, "exact_match")
    assert_generated(first)
    assert_reused(ask(client, QUESTION, "exact_match"), first)
    assert_generated(ask(client, PARAPHRASE, "exact_match"))


@pytest.mark.parametrize("approach, threshold",
                         [("semantic_fixed", 0.80), ("semantic_calibrated", 0.96)])
def test_semantic(client, approach, threshold):
    first = ask(client, QUESTION, approach)
    assert_generated(first)
    assert first["threshold"] == pytest.approx(threshold)
    same = ask(client, QUESTION, approach)
    assert_reused(same, first)
    assert same["similarity"] == pytest.approx(1.0, abs=1e-4)
    near = ask(client, PARAPHRASE, approach)
    assert near["cache_hit"] == (near["similarity"] >= threshold)
    other = ask(client, UNRELATED, approach)
    assert_generated(other)
    assert other["similarity"] < threshold


def test_context_and_model_settings_are_isolated(client, folder):
    assert_generated(ask(client, QUESTION, "exact_match", context="Answer for a child."))
    with running(make_service(folder, llm_max_tokens=120)) as other:
        assert_generated(ask(other, QUESTION, "exact_match"))


def test_cache_survives_a_restart_and_reset_works(client, folder):
    original = ask(client, "What is a hash table?", "exact_match")
    with running(make_service(folder)) as restarted:
        hit = ask(restarted, "What is a hash table?", "exact_match")
        assert_reused(hit, original)
        assert restarted.reset("exact_match") > 0
        assert stored(restarted, "exact_match") == 0
        assert_generated(ask(restarted, "What is a hash table?", "exact_match"))


def test_a_missing_model_is_reported_not_answered(tmp_path):
    with running(make_service(tmp_path, llm_model="no-such-model:1b")) as service:
        llm = service.status()["llm"]
        assert (llm["state"], llm["ready"]) == ("model_missing", False)
        with pytest.raises(Exception):
            ask(service, "hello", "no_cache")
