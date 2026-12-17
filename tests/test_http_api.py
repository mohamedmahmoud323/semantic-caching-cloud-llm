"""The HTTP front. The LLM and embedder are TEST DOUBLES; the server is real, on localhost."""

import json
import threading
import urllib.error
import urllib.request

import pytest
from service_support import fake_service, running

from semcache.http_api import load_token, make_server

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


def test_token_comes_from_the_environment_and_must_be_long_enough():
    assert load_token({"SEMCACHE_API_TOKEN": "a" * 20}) == "a" * 20
    with pytest.raises(SystemExit):
        load_token({})
    with pytest.raises(SystemExit):
        load_token({"SEMCACHE_API_TOKEN": "short"})
