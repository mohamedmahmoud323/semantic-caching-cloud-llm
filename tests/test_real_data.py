"""Checks on the prepared QQP files. Skipped where the data has not been prepared.

No test-split request is run or scored: only file identity and leakage are checked.
"""

import json
from collections import Counter

import pytest

from semcache.config import PROJECT_ROOT
from semcache.experiments import assert_no_leakage, file_sha256, load_workload

DATA = PROJECT_ROOT / "data" / "processed"
MANIFEST = PROJECT_ROOT / "docs" / "dataset" / "manifest.json"

pytestmark = pytest.mark.skipif(not DATA.exists(), reason="dataset not prepared")


def _manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_files_match_the_manifest():
    for name, digest in _manifest()["files_sha256"].items():
        assert file_sha256(DATA / name) == digest, name


def test_no_leakage_between_splits():
    items = {
        split: [i for p in sorted((DATA / split).glob("workload_*.jsonl"))
                for i in load_workload(p)]
        for split in ("calibration", "test")
    }
    assert len(items["calibration"]) == len(items["test"]) == 6000
    assert_no_leakage(items["calibration"], items["test"])

    clusters = {}
    for split in items:
        with open(DATA / split / "pairs.jsonl", encoding="utf-8") as handle:
            pairs = [json.loads(line) for line in handle]
        clusters[split] = {p[k] for p in pairs for k in ("c1", "c2")}
    assert not clusters["calibration"] & clusters["test"]


def test_streams_have_the_declared_mix():
    for path in DATA.glob("*/workload_*.jsonl"):
        counts = Counter(i.category for i in load_workload(path))
        assert counts == {
            "unrelated": 800, "paraphrase": 600, "exact_repeat": 300, "hard_negative": 300,
        }, path
