"""The HTTP front. The LLM and embedder are TEST DOUBLES; the server is real, on localhost."""

import json
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager

import pytest
from conftest import FakeLLM
from service_support import fake_service, running

from semcache.http_api import load_token, make_server
from semcache.llm import LLMError

TOKEN = "t" * 24


@pytest.fixture
def api(tmp_path):
    with running(fake_service(tmp_path)) as service:
        server = make_server(service, TOKEN, "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server, f"http://127.0.0.1:{server.server_address[1]}"
        server.shutdown()
        server.server_close()


def call(url, method="GET", body=None, token=TOKEN, raw=None):
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["X-Api-Token"] = token
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_health_needs_no_token_and_waits_for_readiness(api):
    server, url = api
    assert call(url + "/health", token=None)[0] == 503
    server.ready.set()
    assert call(url + "/health", token=None) == (200, {"status": "ok"})


def test_requests_without_the_right_token_are_refused(api):
    _, url = api
    for token in (None, "", "wrong", TOKEN[:-1]):
        assert call(url + "/ask", "POST", {"question": "What is AWS?"}, token=token)[0] == 401
        assert call(url + "/status", token=token)[0] == 401


def test_ask_runs_the_pipeline_and_the_second_ask_hits_the_cache(api):
    _, url = api
    first = call(url + "/ask", "POST", {"question": "What is AWS?", "approach": "semantic_fixed"})
    assert first[0] == 200 and first[1]["cache_hit"] is False
    second = call(url + "/ask", "POST", {"question": "Explain AWS", "approach": "semantic_fixed"})
    assert second[0] == 200 and second[1]["cache_hit"] is True


def test_bad_requests_are_rejected_not_answered(api):
    _, url = api
    ask = url + "/ask"
    assert call(ask, "POST", {"question": "What is AWS?", "approach": "nope"})[0] == 400
    assert call(ask, "POST", {"question": ""})[0] == 400
    assert call(ask, "POST", {"approach": "exact_match"})[0] == 400
    assert call(ask, "POST", raw=b"not json")[0] == 400
    assert call(ask, "POST", raw=b"x" * 20000)[0] == 400
    assert call(url + "/other", "POST", {"question": "x"})[0] == 404


def test_status_with_token(api):
    _, url = api
    status, body = call(url + "/status")
    assert status == 200 and "approaches" in body


# --- admission control (bounded in-flight requests, 503 + Retry-After) -------------------------------
# The LLM is a TEST DOUBLE that blocks until released, so "busy" is exact and nothing sleeps.


class GatedLLM(FakeLLM):
    def __init__(self, fail=False):
        super().__init__()
        self.release = threading.Event()
        self.entered = threading.Semaphore(0)
        self.fail = fail
        self.reached = 0

    def generate(self, prompt, context=""):
        self.reached += 1
        self.entered.release()
        assert self.release.wait(20), "test never released the model"
        if self.fail:
            raise LLMError("boom")
        return super().generate(prompt, context)


@contextmanager
def gated_server(tmp_path, max_inflight=2, retry_after=7, fail=False):
    llm = GatedLLM(fail)
    with running(fake_service(tmp_path, llm=llm)) as service:
        server = make_server(service, TOKEN, "127.0.0.1", 0, max_inflight, retry_after)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server, f"http://127.0.0.1:{server.server_address[1]}", llm
        finally:
            llm.release.set()
            server.shutdown()
            server.server_close()


def ask(url, question):
    request = urllib.request.Request(
        url + "/ask", data=json.dumps({"question": question, "approach": "no_cache"}).encode(),
        method="POST", headers={"Content-Type": "application/json", "X-Api-Token": TOKEN})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, dict(response.headers), json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), json.loads(exc.read())


def start_asks(url, questions):
    """Fire the questions from separate threads; returns (threads, results list filled as they finish)."""
    results, threads = [], []
    for question in questions:
        thread = threading.Thread(target=lambda q=question: results.append(ask(url, q)))
        thread.start()
        threads.append(thread)
    return threads, results


def wait_entered(llm, count):
    for _ in range(count):
        assert llm.entered.acquire(timeout=10), "request never reached the model"


def test_normal_concurrent_requests_within_the_limit_all_succeed(tmp_path):
    with gated_server(tmp_path, max_inflight=3) as (server, url, llm):
        threads, results = start_asks(url, ["What is AWS?", "What is S3?", "What is DNS?"])
        wait_entered(llm, 3)
        llm.release.set()
        for thread in threads:
            thread.join(10)
        assert sorted(r[0] for r in results) == [200, 200, 200]
        assert {r[2]["answer"] for r in results} == {f"answer to: {q}" for q in ("What is AWS?", "What is S3?", "What is DNS?")}
        assert server._inflight == 0


def test_overload_is_rejected_at_once_with_503_and_retry_after(tmp_path):
    with gated_server(tmp_path, max_inflight=2, retry_after=7) as (server, url, llm):
        threads, results = start_asks(url, ["What is AWS?", "What is S3?"])
        wait_entered(llm, 2)                      # both slots are taken and the model is busy
        started = time.perf_counter()
        status, headers, body = ask(url, "What is DNS?")
        assert time.perf_counter() - started < 5  # rejected immediately, not queued
        assert status == 503 and headers["Retry-After"] == "7"
        assert body == {"error": "overloaded", "retry_after_seconds": 7}
        assert llm.reached == 2                   # the rejected request never reached the model
        assert results == []                      # the two admitted requests are still running
        llm.release.set()
        for thread in threads:
            thread.join(10)
        assert sorted(r[0] for r in results) == [200, 200]   # admitted requests finish normally


def test_instance_recovers_after_an_overload(tmp_path):
    with gated_server(tmp_path, max_inflight=1) as (server, url, llm):
        threads, results = start_asks(url, ["What is AWS?"])
        wait_entered(llm, 1)
        assert ask(url, "What is S3?")[0] == 503
        assert ask(url, "What is DNS?")[0] == 503
        llm.release.set()
        threads[0].join(10)
        assert results[0][0] == 200 and server._inflight == 0
        status, _, body = ask(url, "What is DNS?")   # the freed slot accepts work again
        assert status == 200 and body["answer"] == "answer to: What is DNS?"


def test_slot_is_released_when_the_model_fails(tmp_path):
    with gated_server(tmp_path, max_inflight=1, fail=True) as (server, url, llm):
        llm.release.set()
        for _ in range(3):                         # would turn into 503 if a failed call leaked its slot
            assert ask(url, "What is AWS?")[0] == 502
        assert server._inflight == 0


def test_refused_and_malformed_requests_do_not_use_or_need_a_slot(tmp_path):
    with gated_server(tmp_path, max_inflight=1) as (server, url, llm):
        threads, _ = start_asks(url, ["What is AWS?"])
        wait_entered(llm, 1)                       # the only slot is taken
        assert call(url + "/ask", "POST", {"question": "x"}, token="wrong")[0] == 401
        assert call(url + "/ask", "POST", raw=b"not json")[0] == 400
        assert call(url + "/status")[0] == 200     # other endpoints stay available while busy
        assert server._inflight == 1
        llm.release.set()
        threads[0].join(10)


def test_limits_come_from_the_environment():
    env = {"SEMCACHE_MAX_INFLIGHT": "5", "SEMCACHE_RETRY_AFTER_SECONDS": "12"}
    server = make_server(object(), TOKEN, "127.0.0.1", 0, env=env)
    assert (server.max_inflight, server.retry_after) == (5, 12)
    server.server_close()
    fallback = make_server(object(), TOKEN, "127.0.0.1", 0, env={"SEMCACHE_MAX_INFLIGHT": "junk"})
    assert (fallback.max_inflight, fallback.retry_after) == (2, 30)
    fallback.server_close()


def test_token_comes_from_the_environment_and_must_be_long_enough():
    assert load_token({"SEMCACHE_API_TOKEN": "a" * 20}) == "a" * 20
    with pytest.raises(SystemExit):
        load_token({})
    with pytest.raises(SystemExit):
        load_token({"SEMCACHE_API_TOKEN": "short"})
