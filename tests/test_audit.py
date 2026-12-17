"""Regression tests from the second audit. Every LLM and embedder here is a test double."""

import json

import boto3
import httpx
import pytest
from botocore.stub import Stubber

from service_support import TABLE, app_settings, running
from conftest import FakeLLM, TableEmbedder
from semcache.cache import ExactMatchCache, SemanticCache
from semcache.experiments import WorkloadItem, save_workload, team_review
from semcache.fingerprint import config_fingerprint
from semcache.llm.bedrock import BedrockProvider
from semcache.llm.openai_compatible import OpenAICompatibleProvider
from semcache.metrics.records import JsonlRecorder, RequestRecord, summarise
from semcache.pipeline import handle_query
from semcache.service import CacheService


@pytest.mark.parametrize("reason", ["stop", "length", None])
def test_openai_finish_reason_is_recorded(reason):
    def reply(request):
        choice = {"message": {"content": "hi"}} | ({"finish_reason": reason} if reason else {})
        return httpx.Response(
            200, json={"choices": [choice], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
        )

    client = httpx.Client(transport=httpx.MockTransport(reply))
    llm = OpenAICompatibleProvider("m", "http://llm.test/v1", "k", 0.0, 50, 5, client=client)
    assert llm.generate("q").finish_reason == reason


@pytest.mark.parametrize("stop, expected", [
    ("end_turn", "stop"), ("max_tokens", "length"), ("guardrail_intervened", "guardrail_intervened"),
])
def test_bedrock_stop_reason_uses_the_same_words(stop, expected):
    client = boto3.client("bedrock-runtime", region_name="us-east-1",
                          aws_access_key_id="test", aws_secret_access_key="test")
    llm = BedrockProvider("m", "us-east-1", 0.0, 50, 5, client=client)
    with Stubber(client) as stub:
        stub.add_response("converse", {
            "output": {"message": {"role": "assistant", "content": [{"text": "hi"}]}},
            "stopReason": stop,
            "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
            "metrics": {"latencyMs": 1},
        })
        assert llm.generate("q").finish_reason == expected


def record(llm_called=True, finish_reason="stop"):
    return RequestRecord(
        "r", "q", "no_cache", not llm_called, llm_called, "p", "m", "h", 1, 1, 0, 0, 1.0,
        finish_reason=finish_reason if llm_called else None,
    )


def test_truncation_count_is_unknown_rather_than_zero():
    known = [record(), record(finish_reason="length"), record(llm_called=False)]
    assert summarise(known)["truncated_llm_answers"] == 1
    assert summarise([record(), record(finish_reason=None)])["truncated_llm_answers"] is None


@pytest.mark.parametrize("semantic", [False, True])
def test_a_new_output_limit_does_not_reuse_old_answers(store, semantic):
    embedder = TableEmbedder(TABLE)

    def ask(limit):
        llm = FakeLLM()
        llm.max_tokens = limit
        if semantic:
            fingerprint = config_fingerprint(llm, embedder)
            cache = SemanticCache(store, embedder, 0.8, "n", fingerprint)
        else:
            cache = ExactMatchCache(store, "n", config_fingerprint(llm))
        return handle_query("What is AWS?", "id", "run", cache, llm).record.cache_hit

    assert ask(200) is False
    assert ask(512) is False  # same namespace and question, other generation setting
    assert ask(512) is True
    assert ask(200) is True


class NarrowEmbedder(TableEmbedder):
    """Reads only the first 20 characters, like a model with a small token window."""

    def fits(self, text):
        return len(text) <= 20

    def encode(self, texts):
        return super().encode([t[:20] for t in texts])


def test_a_question_too_long_to_embed_is_never_reused(store):
    one, two = "the same beginning, then A", "the same beginning, then B"
    embedder = NarrowEmbedder({"the same beginning, ": [1, 0]})
    llm = FakeLLM()
    cache = SemanticCache(store, embedder, 0.8, "n", config_fingerprint(llm, embedder))
    results = [handle_query(q, "id", "run", cache, llm) for q in (one, two, one)]
    assert [r.record.cache_hit for r in results] == [False, False, False]
    assert [r.answer for r in results] == [f"answer to: {q}" for q in (one, two, one)]
    assert store.entries("n") == []
    assert results[0].record.similarity is None and embedder.calls == 0


def test_a_remote_endpoint_is_not_probed_and_stays_unverified(tmp_path):
    def never(request):
        raise AssertionError("a remote endpoint was called by a status check")

    llm = OpenAICompatibleProvider(
        "m", "https://llm.example/v1", "k", 0.0, 50, 5,
        client=httpx.Client(transport=httpx.MockTransport(never)),
    )
    service = CacheService(app_settings(tmp_path), llm=llm, embedder=TableEmbedder(TABLE))
    with running(service):
        status = service.status()["llm"]
    assert (status["state"], status["ready"]) == ("configured_unverified", True)


def test_team_review_is_blind_blank_and_scored_only_when_filled(tmp_path):
    runs = []
    for arm in ("semantic_fixed", "semantic_calibrated"):
        recorder = JsonlRecorder(tmp_path / arm / "requests.jsonl")
        recorder.write(RequestRecord(
            "r", "calibration-b", arm, True, False, "p", "m", "h", 0, 0, 1, 1, 1.0,
            similarity=0.97, matched_query_id="calibration-a", answer="- a list",
            question_match_correct=True,
        ))
        runs.append(tmp_path / arm)
    workload = tmp_path / "workload.jsonl"
    save_workload(
        [WorkloadItem("calibration-a", "First?", 1, "unique"),
         WorkloadItem("calibration-b", "Second?", 1, "paraphrase")], workload,
    )
    folder = tmp_path / "review"
    items = team_review.reuse_items(runs, workload, size=5, seed=0)
    team_review.write_sheets(folder, "reuse", items, ["ann", "bob"], seed=0)

    sheet = (folder / "reuse_ann.csv").read_text(encoding="utf-8-sig")
    header, row = sheet.splitlines()[:2]
    assert len(sheet.splitlines()) == 2  # the same case in both arms is shown once
    assert not any(word in sheet for word in ("semantic", "0.97", "True", "duplicate"))
    assert row.endswith(",,,") and " - a list" in row  # blank, and not a formula
    with pytest.raises(ValueError, match="filled"):
        team_review.score(folder, "reuse")
    with pytest.raises(FileExistsError):
        team_review.write_sheets(folder, "reuse", items, ["ann"], seed=0)

    for member, verdict in (("ann", "yes"), ("bob", "no")):
        path = folder / f"reuse_{member}.csv"
        text = path.read_text(encoding="utf-8-sig").replace(",,,", f",{verdict},no,")
        path.write_text(text, encoding="utf-8-sig")
    result = team_review.score(folder, "reuse")
    groups = result["questions"]["reuse_ok"]["by_group"]
    assert set(groups) == {"semantic_fixed", "semantic_calibrated"}
    assert groups["semantic_fixed"]["share_yes"] == 0.5
    assert result["reviewers"] == ["ann", "bob"]


def test_fleiss_kappa():
    assert team_review.fleiss_kappa([["yes", "yes"], ["no", "no"]]) == 1
    assert team_review.fleiss_kappa([["yes", "no"], ["no", "yes"]]) == -1
    assert team_review.fleiss_kappa([["yes", "yes"]]) is None


def test_no_model_is_named_when_no_provider_is_in_use(tmp_path):
    """A model left in .env must not be reported as the one in use."""
    settings = app_settings(tmp_path, llm_provider="none", llm_model="left-in-env")
    with running(CacheService(settings, embedder=TableEmbedder(TABLE))) as service:
        assert service.status()["llm"]["model"] is None
