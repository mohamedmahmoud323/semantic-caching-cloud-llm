"""Helpers for service and CLI tests. The LLM here is a TEST DOUBLE; all paths are temporary."""

import json
from contextlib import contextmanager

from conftest import FakeLLM, TableEmbedder
from semcache.config import Settings
from semcache.service import CacheService, namespace

TABLE = {
    "warm up": [1, 1],
    "What is AWS?": [1, 0],
    "Explain AWS": [0.99, 0.05],   # cosine about .999
    "What is S3?": [0.85, 0.52],   # cosine about .85: a hit at .80, a miss at .96
    "What is DNS?": [0, 1],
}
ARMS = ["no_cache", "exact_match", "semantic_fixed", "semantic_calibrated"]


def app_settings(folder, verified_price=False, **overrides) -> Settings:
    pricing = folder / "pricing.toml"
    pricing.write_text(
        '[models."fake-model"]\ninput_per_million = 1.0\noutput_per_million = 2.0\n'
        f'source = "test"\nas_of = "2026-01-01"\nverified = {str(verified_price).lower()}\n',
        encoding="utf-8",
    )
    calibration = folder / "calibration.json"
    calibration.write_text(json.dumps({
        "embedding_model": "ibm-granite/granite-embedding-30m-english",
        "embedding_revision": Settings.model_fields["embedding_revision"].default,
        "threshold": 0.96,
    }), encoding="utf-8")
    values = {
        "db_path": folder / "cache.db",
        "pricing_path": pricing,
        "calibration_path": calibration,
        "app_log_path": folder / "requests.jsonl",
        "results_dir": folder / "results",
        "dataset_manifest_path": folder / "manifest.json",
    }
    return Settings(**(values | overrides))


def fake_service(folder, llm=None, embedder=None, **settings) -> CacheService:
    """A service with test doubles. Call start() (or use `running`) before querying."""
    return CacheService(
        app_settings(folder, **settings), llm=llm or FakeLLM(),
        embedder=embedder or TableEmbedder(TABLE), allow_test_double=True,
    )


def stored(service: CacheService, approach: str) -> int:
    """Number of entries one approach's cache holds (read from the store, not the service)."""
    return service.store.search(namespace(approach), limit=0)[1]


@contextmanager
def running(service: CacheService):
    service.start()
    try:
        yield service
    finally:
        service.stop()
