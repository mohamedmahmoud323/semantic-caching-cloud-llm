"""Pipeline, metrics, cost, leakage check and runner guard (hand-worked values)."""

import pytest

from semcache.cache import ExactMatchCache, NoCache
from semcache.fingerprint import config_fingerprint
from semcache.config import PROJECT_ROOT
from semcache.experiments import (
    WorkloadItem, assert_no_leakage, check_runnable, load_workload, save_workload,
)
from semcache.metrics import JsonlRecorder, ModelPrice, llm_cost_usd, load_prices, summarise
from semcache.pipeline import handle_query

QUERIES = ["What is AWS?", "  what IS aws? ", "What is S3?"]


def _run(cache, llm):
    return [handle_query(q, f"q{n}", "test", cache, llm).record for n, q in enumerate(QUERIES)]


def test_no_cache_always_calls_llm(fake_llm):
    records = _run(NoCache(), fake_llm)
    assert len(fake_llm.calls) == 3
    assert not any(r.cache_hit for r in records)


def test_exact_match_reuses_normalised_text(store, fake_llm):
    records = _run(ExactMatchCache(store, "a1", config_fingerprint(fake_llm)), fake_llm)
    assert [r.cache_hit for r in records] == [False, True, False]
    assert len(fake_llm.calls) == 2
    hit = records[1]
    assert (hit.llm_called, hit.input_tokens, hit.llm_ms) == (False, 0, None)
    assert (hit.saved_input_tokens, hit.saved_output_tokens) == (10, 5)
    assert hit.matched_query_id == "q0"


def test_summary_never_guesses_correctness(store, fake_llm, tmp_path):
    recorder = JsonlRecorder(tmp_path / "run.jsonl")
    for record in _run(ExactMatchCache(store, "a1", config_fingerprint(fake_llm)), fake_llm):
        recorder.write(record)
    records = recorder.read()

    summary = summarise(records)
    assert (summary["requests"], summary["hits"], summary["llm_calls"]) == (3, 1, 2)
    assert (summary["input_tokens"], summary["output_tokens"]) == (20, 10)
    assert summary["incorrect_hit_rate"] is None  # the hit was not assessed

    records[1].question_match_correct = False
    summary = summarise(records)
    assert summary["incorrect_hit_rate"] == pytest.approx(1 / 3)
    assert summary["hit_precision"] == 0.0


def test_cost_formula():
    price = ModelPrice(2.0, 10.0, "test", "2026-01-01", True)
    assert llm_cost_usd(1000, 500, price) == pytest.approx(0.007)


def test_runner_refuses_test_doubles_and_unverified_prices(fake_llm):
    prices = load_prices(PROJECT_ROOT / "config" / "pricing.toml")
    assert not any(p.verified for p in prices.values())
    with pytest.raises(ValueError, match="test doubles"):
        check_runnable(fake_llm, prices)
    fake_llm.is_test_double = False  # isolate the price check
    with pytest.raises(ValueError, match="verified price"):
        check_runnable(fake_llm, prices)


def test_leakage_check(tmp_path):
    calibration = [WorkloadItem("1", "What is AWS?", "c1", "new")]
    test = [WorkloadItem("2", "What is S3?", "c2", "new")]
    assert_no_leakage(calibration, test)
    with pytest.raises(ValueError, match="1 shared clusters"):
        assert_no_leakage(calibration, [WorkloadItem("3", "Explain AWS", "c1", "paraphrase")])
    with pytest.raises(ValueError, match="1 shared texts"):
        assert_no_leakage(calibration, [WorkloadItem("4", "what is aws?", "c9", "new")])

    digest = save_workload(test, tmp_path / "w.jsonl")
    assert load_workload(tmp_path / "w.jsonl") == test
    assert len(digest) == 64
