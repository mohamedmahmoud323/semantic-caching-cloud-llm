"""Experiment runner, comparison and review.

All runs here use TEST DOUBLES in temporary folders and are marked
`evidence: false`. None of their numbers is a result.
"""

import csv
import json

import pytest

from conftest import FakeLLM, TableEmbedder
from semcache.config import PROJECT_ROOT
from semcache.experiments import RunConfig, WorkloadItem, run_experiment, save_workload
from semcache.experiments.compare import compare_runs
from semcache.experiments.review import export_review, summarise_review
from semcache.llm.base import LLMError
from semcache.metrics import JsonlRecorder, ModelPrice

PRICES = {"fake-model": ModelPrice(1.0, 2.0, "test", "2026-01-01", False)}
TABLE = {
    "warm up": [1, 1],
    "What is AWS?": [1, 0],
    "Explain AWS": [0.99, 0.05],
    "What is S3?": [0.85, 0.52],   # cosine about .85 with AWS: wrong reuse at .80
    "What is DNS?": [0, 1],
}
ITEMS = [
    WorkloadItem(f"calibration-{n}", text, cluster, "x")
    for n, (text, cluster) in enumerate([
        ("What is AWS?", "A"), ("Explain AWS", "A"), ("What is AWS?", "A"),
        ("What is S3?", "S"), ("What is DNS?", "D"), ("Explain AWS", "A"),
    ])
]


@pytest.fixture
def workload(tmp_path):
    path = tmp_path / "workload.jsonl"
    save_workload(ITEMS, path)
    return path


def _run(tmp_path, workload, arm, run_id=None, llm=None, **kwargs):
    config = RunConfig(
        run_id or arm, arm, workload, tmp_path / "runs",
        threshold=0.9 if arm == "semantic_calibrated" else None,
        infra_usd_per_hour=kwargs.pop("rate", None), retry_wait_seconds=0,
    )
    return run_experiment(
        config, llm or FakeLLM(), PRICES, TableEmbedder(TABLE), development=True, **kwargs
    )


def _log(tmp_path, run_id):
    return JsonlRecorder(tmp_path / "runs" / run_id / "requests.jsonl").read()


class FailingLLM(FakeLLM):
    def __init__(self, fail_calls):
        super().__init__()
        self.fail_calls, self.attempts = set(fail_calls), 0

    def generate(self, prompt, context=""):
        self.attempts += 1
        if self.attempts in self.fail_calls:
            raise LLMError("injected failure")
        return super().generate(prompt, context)


def test_four_arms_on_identical_requests(tmp_path, workload):
    expected_hits = {
        "no_cache": 0, "exact_match": 2, "semantic_fixed": 4, "semantic_calibrated": 3,
    }
    for arm, hits in expected_hits.items():
        metadata = _run(tmp_path, workload, arm)
        summary = metadata["summary"]
        assert metadata["status"] == "complete" and metadata["evidence"] is False
        assert (summary["requests"], summary["hits"], summary["misses"]) == (6, hits, 6 - hits)
        assert summary["llm_calls"] == 6 - hits
        assert summary["input_tokens"] == 10 * (6 - hits)
        assert summary["llm_cost_usd"] == pytest.approx((6 - hits) * 20 / 1e6)
        assert summary["infra_cost_usd"] is None and summary["total_cost_usd"] is None
        assert [r.query_id for r in _log(tmp_path, arm)] == [i.query_id for i in ITEMS]
        assert (tmp_path / "runs" / arm / "summary.csv").exists()
    # .80 reuses the AWS answer for the S3 question; .90 does not.
    assert _log(tmp_path, "semantic_fixed")[3].question_match_correct is False
    assert not _log(tmp_path, "semantic_calibrated")[3].cache_hit


def test_runs_are_reproducible_and_start_empty(tmp_path, workload):
    def decisions(run_id):
        return [(r.cache_hit, r.matched_query_id, r.similarity, r.answer)
                for r in _log(tmp_path, run_id)]

    _run(tmp_path, workload, "semantic_fixed", "first")
    _run(tmp_path, workload, "semantic_fixed", "second")
    assert decisions("first") == decisions("second")
    with pytest.raises(FileExistsError):
        _run(tmp_path, workload, "semantic_fixed", "first")


@pytest.mark.parametrize("arm", ["exact_match", "semantic_fixed", "semantic_calibrated"])
def test_resume_matches_an_uninterrupted_run(tmp_path, workload, arm):
    _run(tmp_path, workload, arm, "whole")
    failing = FailingLLM(fail_calls=range(2, 9))  # the second real call never succeeds
    with pytest.raises(LLMError):
        _run(tmp_path, workload, arm, "cut", llm=failing)
    metadata = json.loads((tmp_path / "runs" / "cut" / "metadata.json").read_text())
    assert metadata["status"] == "incomplete"
    log = tmp_path / "runs" / "cut" / "requests.jsonl"
    log.write_bytes(log.read_bytes() + b'{"half a li')  # simulated crash mid-write

    llm = FakeLLM()
    resumed = _run(tmp_path, workload, arm, "cut", llm=llm, resume=True)
    assert resumed["status"] == "complete"
    whole, cut = _log(tmp_path, "whole"), _log(tmp_path, "cut")
    assert [(r.query_id, r.cache_hit, r.answer) for r in whole] == [
        (r.query_id, r.cache_hit, r.answer) for r in cut
    ]
    assert len(llm.calls) < len(ITEMS)  # logged requests were not sent again


def test_resume_refuses_a_changed_configuration(tmp_path, workload):
    _run(tmp_path, workload, "exact_match", "r")
    other = FakeLLM()
    other.max_tokens = 1
    with pytest.raises(ValueError, match="max_tokens"):
        _run(tmp_path, workload, "exact_match", "r", llm=other, resume=True)


def test_transient_failures_are_retried_and_counted(tmp_path, workload):
    metadata = _run(tmp_path, workload, "no_cache", llm=FailingLLM(fail_calls=[1, 2]))
    assert metadata["summary"]["failed_llm_attempts"] == 2
    assert metadata["summary"]["llm_calls"] == 6


def test_guards(tmp_path, workload):
    config = RunConfig("g", "no_cache", workload, tmp_path / "runs")
    with pytest.raises(ValueError, match="test doubles"):
        run_experiment(config, FakeLLM(), PRICES)
    with pytest.raises(ValueError, match="results/"):
        run_experiment(
            RunConfig("g", "no_cache", workload, PROJECT_ROOT / "results"),
            FakeLLM(), PRICES, development=True,
        )
    reserved = tmp_path / "reserved.jsonl"
    save_workload([WorkloadItem("test-s1-0", "What is AWS?", "A", "x")], reserved)
    with pytest.raises(ValueError, match="test split"):
        _run(tmp_path, reserved, "no_cache")
    with pytest.raises(ValueError, match="calibrated threshold"):
        run_experiment(
            RunConfig("g", "semantic_calibrated", workload, tmp_path / "runs"),
            FakeLLM(), PRICES, development=True,
        )


def test_comparison_and_review(tmp_path, workload):
    arms = ["no_cache", "exact_match", "semantic_fixed", "semantic_calibrated"]
    for arm in arms:
        _run(tmp_path, workload, arm, rate=0.0832)
    out = tmp_path / "comparison"
    rows = compare_runs([tmp_path / "runs" / a for a in arms], out)
    by_arm = {r["arm"]: r for r in rows}
    assert by_arm["no_cache"]["llm_cost_saving"] == 0
    assert by_arm["exact_match"]["llm_cost_saving"] == pytest.approx(1 / 3)
    assert by_arm["exact_match"]["total_cost_usd"] is not None
    assert (out / "comparison.png").stat().st_size > 10_000
    with open(out / "comparison.csv", encoding="utf-8") as handle:
        assert len(list(csv.DictReader(handle))) == 4

    run_dir = tmp_path / "runs" / "semantic_fixed"
    path = export_review(run_dir, workload)
    assert summarise_review(path)["reuse_ok_rate"] is None
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    for row, mark in zip(rows, ["yes", "yes", "no", "yes"]):
        row["answer_reuse_ok"] = mark
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    assert summarise_review(path)["reuse_ok_rate"] == 0.75
    with pytest.raises(FileExistsError):
        export_review(run_dir, workload)


def test_comparison_refuses_mismatched_runs(tmp_path, workload):
    _run(tmp_path, workload, "no_cache")
    other = FakeLLM()
    other.max_tokens = 1
    _run(tmp_path, workload, "exact_match", llm=other)
    with pytest.raises(ValueError, match="max_tokens"):
        compare_runs([tmp_path / "runs" / "no_cache", tmp_path / "runs" / "exact_match"],
                     tmp_path / "c")
