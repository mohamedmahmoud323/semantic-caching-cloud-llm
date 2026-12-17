"""A local model server: health states, honest costs and pilot runs.

These use a fake HTTP transport or a test double. tests/test_real_ollama.py uses the model.
"""

import httpx
import pytest

from service_support import TABLE, app_settings, running, stored
from conftest import FakeLLM, TableEmbedder
from semcache.experiments import RunConfig, WorkloadItem, run_experiment, save_workload
from semcache.experiments.runner import check_runnable
from semcache.llm.openai_compatible import OpenAICompatibleProvider
from semcache.metrics import ModelPrice
from semcache.service import CacheService, Unavailable

from semcache.llm.base import LLMError

LOCAL = "http://127.0.0.1:11434/v1"


def provider(handler, url=LOCAL, model="qwen"):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatibleProvider(model, url, "", 0.0, 200, 5, client=client)


def server(models=("qwen",), chat_status=200):
    def handle(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in models]})
        return httpx.Response(chat_status, json={
            "id": "r1", "choices": [{"message": {"content": "from the mock transport"}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3},
        })
    return handle


def refused(request):
    raise httpx.ConnectError("refused", request=request)


def timed_out(request):
    raise httpx.ReadTimeout("timed out", request=request)


def test_health_states():
    assert provider(server()).health() is None
    assert provider(server(models=[])).health()[0] == "model_missing"
    assert "ollama pull qwen" in provider(server(models=["other"])).health()[1]
    assert provider(refused).health()[0] == "unreachable"
    assert provider(timed_out).health()[0] == "unreachable"
    assert provider(lambda r: httpx.Response(200, text="<html>")).health()[0] == "unreachable"


def test_remote_endpoints_are_not_probed():
    assert provider(refused, url="https://llm.example/v1").health() is None


def app(tmp_path, llm):
    return CacheService(
        app_settings(tmp_path), llm=llm, embedder=TableEmbedder(TABLE), allow_test_double=True
    )


def test_status_follows_the_server_and_recovers(tmp_path):
    state = {"up": False}

    def handle(request):
        return server()(request) if state["up"] else refused(request)

    with running(app(tmp_path, provider(handle))) as service:
        assert service.status()["llm"]["ready"] is False
        state["up"] = True
        assert service.status()["llm"]["state"] == "configured_unverified"


def test_local_cost_is_unavailable_never_zero(tmp_path):
    with running(app(tmp_path, provider(server()))) as service:
        body = service.query("What is AWS?", "no_cache")
    assert body["cost_usd"] is None and body["estimated_avoided_cost_usd"] is None
    assert "no per-token API charge" in body["cost_note"]
    assert body["tokens"]["input"] == 7


def test_model_timeout_is_an_error_without_a_cache_entry(tmp_path):
    def handle(request):
        if request.url.path.endswith("/models"):
            return server()(request)
        return timed_out(request)

    with running(app(tmp_path, provider(handle))) as service:
        with pytest.raises(LLMError):
            service.query("What is AWS?", "exact_match")
        assert stored(service, "exact_match") == 0


def test_a_local_model_may_run_without_a_price_a_remote_one_may_not():
    check_runnable(provider(server()), {})
    with pytest.raises(ValueError, match="no verified price"):
        check_runnable(provider(server(), url="https://llm.example/v1"), {})
    with pytest.raises(ValueError, match="no verified price"):
        check_runnable(provider(server()), {"qwen": ModelPrice(1, 2, "s", "d", False)})


def test_limit_replays_a_prefix_and_blocks_a_resume_with_another(tmp_path):
    workload = tmp_path / "w.jsonl"
    save_workload(
        [WorkloadItem(f"calibration-{i}", "What is AWS?", "A", "x") for i in range(5)], workload
    )

    def run(limit, **extra):
        config = RunConfig("r", "exact_match", workload, tmp_path / "out", limit=limit)
        return run_experiment(config, FakeLLM(), {}, development=True, **extra)

    first = run(3)
    assert (first["workload_requests"], first["summary"]["requests"]) == (3, 3)
    assert first["local"] is False and first["evidence"] is False
    with pytest.raises(ValueError, match="configuration changed"):
        run(4, resume=True)
    with pytest.raises(ValueError, match="limit"):
        run(0)
