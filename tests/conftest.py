"""Test fixtures and TEST DOUBLES.

The doubles here exist only to test code paths offline. Nothing they produce is
experimental evidence; the runner rejects them (`is_test_double`).
"""

import hashlib
import os

import numpy as np
import pytest

from semcache.config import Settings
from semcache.llm.base import LLMProvider, LLMResponse
from semcache.storage.sqlite_store import SQLiteStore


class FakeLLM(LLMProvider):
    name = "fake-test-double"
    model_id = "fake-model"
    is_test_double = True

    def __init__(self):
        self.calls = []

    def generate(self, prompt, context=""):
        self.calls.append(prompt)
        return LLMResponse(f"answer to: {prompt}", 10, 5, 1.0, self.model_id, self.name)


class HashEmbedder:
    """Deterministic but meaningless vectors: identical text gives identical vectors."""

    model_id = "hash-test-double"
    revision = "n/a"

    def encode(self, texts):
        rows = []
        for text in texts:
            seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
            vector = np.random.default_rng(seed).standard_normal(16).astype(np.float32)
            rows.append(vector / np.linalg.norm(vector))
        return np.stack(rows)


class TableEmbedder:
    """Hand-chosen 2-D vectors, so that similarities in tests are known exactly."""

    model_id = "table-test-double"
    revision = "n/a"

    def __init__(self, table):
        self.table = table
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        rows = np.array([self.table[t] for t in texts], dtype=np.float32)
        return rows / np.linalg.norm(rows, axis=1, keepdims=True)


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    """Tests ignore the developer's environment variables and .env file."""
    for name in list(os.environ):
        if name.startswith("SEMCACHE_") and name != "SEMCACHE_RUN_REAL_MODEL":
            monkeypatch.delenv(name)
    monkeypatch.setitem(Settings.model_config, "env_file", None)


@pytest.fixture
def fake_llm():
    return FakeLLM()


@pytest.fixture
def embedder():
    return HashEmbedder()


@pytest.fixture
def store(tmp_path):
    store = SQLiteStore(tmp_path / "cache.db")
    yield store
    store.close()
