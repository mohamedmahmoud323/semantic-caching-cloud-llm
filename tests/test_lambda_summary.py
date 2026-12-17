"""The results-summary Lambda: pure logic and the no-recursion guard (S3 is a stub)."""

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest


@pytest.fixture
def module(monkeypatch):
    class NoSuchKey(Exception):
        pass

    store = {}

    class Client:
        exceptions = types.SimpleNamespace(NoSuchKey=NoSuchKey)

        def get_object(self, Bucket, Key):
            if Key not in store:
                raise NoSuchKey(Key)
            return {"Body": types.SimpleNamespace(read=lambda: store[Key])}

        def put_object(self, Bucket, Key, Body, **_):
            store[Key] = Body

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda *_: Client()))
    path = Path(__file__).resolve().parents[1] / "deploy" / "lambda" / "summarise_results.py"
    spec = importlib.util.spec_from_file_location("summarise_results", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, store


def event(key):
    return {"Records": [{"s3": {"bucket": {"name": "b"}, "object": {"key": key}}}]}


def test_writes_summary_outside_the_trigger_prefix(module):
    mod, store = module
    rows = [{"arm": "a", "hit_rate": 0.2, "incorrect_hit_rate": 0.0},
            {"arm": "a", "hit_rate": 0.4, "incorrect_hit_rate": 0.02}]
    store["results/runs/r1/decisions_test.json"] = json.dumps(rows).encode()
    store["results/runs/r1/metadata.json"] = b'{"run": "r1"}'
    assert mod.handler(event("results/runs/r1/metadata.json"), None) == {"summarised": ["r1"]}
    assert set(store) - {"results/runs/r1/decisions_test.json", "results/runs/r1/metadata.json"} == {
        "summaries/r1.json", "summaries/r1.md"}
    assert json.loads(store["summaries/r1.json"])["comparison"]["a"]["hit_rate_mean"] == 0.3


@pytest.mark.parametrize("key", ["summaries/r1.json", "results/runs/r1/decisions_test.json",
                                 "results/runs/../x/metadata.json", "results/other/metadata.json",
                                 "results/runs/r1/sub/metadata.json"])
def test_other_keys_are_ignored(module, key):
    mod, store = module
    assert mod.handler(event(key), None) == {"summarised": []}
    assert store == {}


def test_calibration_and_test_splits_are_never_averaged_together(module):
    mod, store = module
    store["results/runs/r2/decisions_calibration.json"] = json.dumps(
        [{"arm": "a", "hit_rate": 1.0, "incorrect_hit_rate": 0.5}]).encode()
    store["results/runs/r2/decisions_test.json"] = json.dumps(
        [{"arm": "a", "hit_rate": 0.2, "incorrect_hit_rate": 0.0}]).encode()
    store["results/runs/r2/metadata.json"] = b"{}"
    mod.handler(event("results/runs/r2/metadata.json"), None)
    summary = json.loads(store["summaries/r2.json"])
    assert summary["comparison"]["a"]["hit_rate_mean"] == 0.2      # the held-out test split only
    assert summary["by_split"]["calibration"]["a"]["hit_rate_mean"] == 1.0
