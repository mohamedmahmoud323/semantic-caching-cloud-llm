"""The application core behind the command-line demo, wired to the real caches and pipeline.

The LLM and embedder are test doubles. This replaces the former HTTP endpoint tests
(tests/test_api.py in the archived web version): the same behaviours, without a web layer.
"""

import json
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor

import boto3
import pytest

from conftest import FakeLLM, TableEmbedder
from semcache.config import PROJECT_ROOT, Settings
from semcache.llm.base import LLMError
from semcache.service import CacheService, Unavailable
from service_support import ARMS, TABLE, app_settings, fake_service, running, stored


@pytest.fixture
def llm():
    return FakeLLM()


@pytest.fixture
def service(tmp_path, llm):
    with running(fake_service(tmp_path, llm)) as service:
        yield service


def ask(service, query, approach="exact_match", **extra):
    return service.query(query, approach, **extra)


def test_status_lists_the_four_approaches(service):
    status = service.status()
    assert [a["id"] for a in status["approaches"]] == ARMS
    assert [a["threshold"] for a in status["approaches"]] == [None, None, 0.80, 0.96]
    assert all(a["available"] for a in status["approaches"])
    assert status["llm"]["ready"] and status["llm"]["test_double"]
    assert status["llm"]["state"] == "configured_unverified"
    ask(service, "What is AWS?")
    assert service.status()["llm"]["state"] == "verified"


@pytest.mark.parametrize("approach, hits", [
    ("no_cache", [False, False, False, False]),
    ("exact_match", [False, True, False, False]),
    ("semantic_fixed", [False, True, True, True]),
    ("semantic_calibrated", [False, True, False, True]),
])
def test_each_approach_runs_its_own_algorithm(service, llm, approach, hits):
    queries = ["What is AWS?", "What is AWS?", "What is S3?", "Explain AWS"]
    results = [ask(service, q, approach) for q in queries]
    assert [r["cache_hit"] for r in results] == hits
    assert len(llm.calls) == hits.count(False)
    second = results[1]
    if approach != "no_cache":
        assert second["source"] == "cache"
        assert second["matched_question"] == "What is AWS?"
        assert second["answer"] == results[0]["answer"]
        assert second["tokens"] == {
            "input": 0, "output": 0, "reused_input": 10, "reused_output": 5,
        }
        assert second["latency_ms"]["llm"] is None
    if approach.startswith("semantic"):
        assert second["similarity"] == pytest.approx(1.0)


def test_approaches_do_not_share_entries(service, llm):
    ask(service, "What is AWS?", "exact_match")
    assert not ask(service, "What is AWS?", "semantic_fixed")["cache_hit"]
    assert len(llm.calls) == 2


def test_context_isolates_answers(service):
    ask(service, "What is AWS?", context="policy A")
    assert not ask(service, "What is AWS?", context="policy B")["cache_hit"]
    assert ask(service, "What is AWS?", context="policy A")["cache_hit"]


@pytest.mark.parametrize("query, context", [
    ("", ""), ("   ", ""), ("x" * 4001, ""), ("ok", "c" * 20001),
])
def test_invalid_input_is_rejected_before_the_llm(service, llm, query, context):
    with pytest.raises(ValueError):
        service.query(query, "exact_match", context)
    assert llm.calls == []


def test_llm_failure_keeps_provider_details_out_of_the_state(tmp_path):
    class Failing(FakeLLM):
        def generate(self, prompt, context=""):
            raise LLMError("AccessDenied for arn:aws:iam::123456789012:role/secret")

    with running(fake_service(tmp_path, Failing())) as service:
        with pytest.raises(LLMError):
            ask(service, "What is AWS?", "no_cache")
        assert service.status()["llm"]["state"] == "error"
        assert "123456789012" not in json.dumps(service.status())
        assert service.analytics()["total"] is None  # nothing was answered


def test_no_provider_means_no_answers_and_no_substitute(tmp_path):
    service = CacheService(app_settings(tmp_path), embedder=TableEmbedder(TABLE))
    with running(service):
        status = service.status()["llm"]
        assert (status["state"], status["ready"], status["test_double"]) == (
            "not_configured", False, False,
        )
        for approach in ARMS:
            with pytest.raises(Unavailable, match="no usable LLM provider"):
                ask(service, "What is AWS?", approach)
        assert stored(service, "semantic_fixed") == 0


def test_application_refuses_a_test_double(tmp_path):
    with pytest.raises(ValueError, match="test double"):
        CacheService(app_settings(tmp_path), llm=FakeLLM())


def test_missing_credentials_are_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(boto3.Session, "get_credentials", lambda self: None)
    for provider, extra in (
        ("bedrock", {}), ("openai_compatible", {"llm_base_url": "https://llm.example/v1"}),
    ):
        folder = tmp_path / provider
        folder.mkdir()
        settings = app_settings(folder, llm_provider=provider, llm_model="m", **extra)
        with running(CacheService(settings, embedder=TableEmbedder(TABLE))) as service:
            assert service.status()["llm"]["state"] == "missing_credentials"
            with pytest.raises(Unavailable):
                ask(service, "What is AWS?", "no_cache")


def test_local_provider_needs_no_key_and_secrets_stay_private(tmp_path):
    settings = app_settings(
        tmp_path, llm_provider="openai_compatible", llm_model="m",
        llm_base_url="http://127.0.0.1:9/v1",
    )
    with running(CacheService(settings, embedder=TableEmbedder(TABLE))) as service:
        # No key is asked for; nothing listens on port 9, so the health check says so.
        llm = service.status()["llm"]
        assert (llm["state"], llm["ready"]) == ("unreachable", False)

    settings = app_settings(
        tmp_path, llm_provider="openai_compatible", llm_model="m",
        llm_base_url="https://llm.example/v1", llm_api_key="sk-very-secret-value",
    )
    with running(CacheService(settings, embedder=TableEmbedder(TABLE))) as service:
        assert "very-secret" not in json.dumps(service.status())


def test_missing_model_and_calibration_disable_only_their_approaches(tmp_path):
    class Broken(TableEmbedder):
        def encode(self, texts):
            raise OSError("no model files")

    with running(fake_service(tmp_path, embedder=Broken(TABLE))) as service:
        available = {a["id"]: a["available"] for a in service.status()["approaches"]}
        assert available == {
            "no_cache": True, "exact_match": True,
            "semantic_fixed": False, "semantic_calibrated": False,
        }
        with pytest.raises(Unavailable):
            ask(service, "What is AWS?", "semantic_fixed")
        ask(service, "What is AWS?", "exact_match")

    missing = tmp_path / "nowhere.json"
    with running(fake_service(tmp_path, calibration_path=missing)) as service:
        available = {a["id"]: a["available"] for a in service.status()["approaches"]}
        assert not available["semantic_calibrated"] and available["semantic_fixed"]


@pytest.mark.parametrize("approach", ["exact_match", "semantic_calibrated"])
def test_reset_empties_the_cache_and_the_index(service, approach):
    ask(service, "What is AWS?", approach)
    ask(service, "What is DNS?", approach)
    assert service.reset(approach) == 2
    assert not ask(service, "What is DNS?", approach)["cache_hit"]
    assert not ask(service, "What is AWS?", approach)["cache_hit"]
    with pytest.raises(ValueError):
        service.reset("no_cache")


def test_entries_persist_across_restarts_but_not_across_settings(tmp_path):
    with running(fake_service(tmp_path)) as service:
        ask(service, "What is AWS?", "semantic_fixed")
        assert stored(service, "semantic_fixed") == 1
    with running(fake_service(tmp_path)) as service:
        assert ask(service, "Explain AWS", "semantic_fixed")["cache_hit"]

    changed = FakeLLM()
    changed.model_id = "another-model"
    with running(fake_service(tmp_path, changed)) as service:
        assert stored(service, "semantic_fixed") == 1  # kept, but not reusable by another model
        assert not ask(service, "What is AWS?", "semantic_fixed")["cache_hit"]


def test_analytics_hand_worked(tmp_path):
    with running(fake_service(tmp_path, verified_price=True)) as service:
        assert service.analytics() == {"total": None, "by_approach": {}}
        for query in ["What is AWS?", "What is AWS?", "What is S3?"]:
            result = ask(service, query)
        assert result["cost_usd"] == pytest.approx(20 / 1e6)  # 10 in x $1 + 5 out x $2
        ask(service, "What is AWS?", "no_cache")
        data = service.analytics()

    total = data["total"]
    assert (total["requests"], total["hits"], total["misses"], total["llm_calls"]) == (4, 1, 3, 3)
    assert total["hit_rate"] == 0.25
    assert (total["input_tokens"], total["output_tokens"]) == (30, 15)
    assert total["llm_cost_usd"] == pytest.approx(60 / 1e6)
    assert total["estimated_avoided_cost_usd"] == pytest.approx(20 / 1e6)
    assert total["incorrect_hits"] is None and total["incorrect_hit_rate"] is None
    assert total["latency_ms_p95"] >= total["latency_ms_p50"] >= 0
    assert set(data["by_approach"]) == {"exact_match", "no_cache"}


def test_unverified_price_gives_no_cost(service):
    result = ask(service, "What is AWS?")
    assert result["cost_usd"] is None and "no verified price" in result["cost_note"]
    assert service.analytics()["total"]["llm_cost_usd"] is None


def test_application_log_has_no_question_text(tmp_path):
    from semcache.logging_setup import configure_logging

    log = tmp_path / "app.log"
    configure_logging(log, console=False)
    with running(fake_service(tmp_path)) as service:
        ask(service, "What is AWS?", context="private context")
    events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in events] == ["service_started", "query"]
    assert "AWS" not in log.read_text() and "private" not in log.read_text()


def test_default_settings_keep_test_data_out_of_the_project():
    assert Settings().results_dir == PROJECT_ROOT / "results"


@pytest.mark.parametrize("approach", ["exact_match", "semantic_fixed"])
def test_simultaneous_identical_questions_leave_one_entry(service, approach):
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: ask(service, "What is AWS?", approach), range(16)))
    assert stored(service, approach) == 1
    assert service.analytics()["total"]["requests"] == 16


def test_analytics_count_only_this_session_while_the_log_keeps_everything(tmp_path):
    with running(fake_service(tmp_path)) as service:
        ask(service, "What is AWS?")
        ask(service, "What is AWS?")
        assert service.analytics()["total"]["requests"] == 2
    with running(fake_service(tmp_path)) as service:
        assert service.analytics() == {"total": None, "by_approach": {}}
        ask(service, "What is S3?")
        assert service.analytics()["total"]["requests"] == 1
        assert len(service.recorder.read()) == 3  # the persistent log still holds all three


def test_truncation_is_reported_when_the_model_says_it_stopped_at_the_limit(tmp_path):
    class Limited(FakeLLM):
        reason = "length"

        def generate(self, prompt, context=""):
            reply = super().generate(prompt, context)
            return replace(reply, finish_reason=self.reason)

    llm = Limited()
    with running(fake_service(tmp_path, llm)) as service:
        cut = ask(service, "What is AWS?")
        assert (cut["finish_reason"], cut["truncated"]) == ("length", True)
        hit = ask(service, "What is AWS?")  # the stored answer: its stop reason is not kept
        assert hit["cache_hit"] and hit["truncated"] is None
        llm.reason = "stop"
        assert ask(service, "What is S3?")["truncated"] is False
        llm.reason = None  # a reply without a stop reason: unknown, never assumed complete
        assert ask(service, "What is DNS?")["truncated"] is None
        assert service.analytics()["total"]["truncated_llm_answers"] is None
        assert [r.finish_reason for r in service.recorder.read()] == ["length", None, "stop", None]
