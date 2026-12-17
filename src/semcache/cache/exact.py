import hashlib
from time import perf_counter_ns

from ..fingerprint import request_scope
from ..storage.sqlite_store import SQLiteStore
from ..text import normalise
from .base import CacheStrategy, Lookup


def text_key(query: str) -> str:
    return hashlib.sha256(normalise(query).encode("utf-8")).hexdigest()


class ExactMatchCache(CacheStrategy):
    """Baseline A1: hit only when the normalised text is identical, in the same scope."""

    name = "exact_match"

    def __init__(self, store: SQLiteStore, namespace: str, fingerprint: str):
        self._store = store
        self.namespace = namespace
        self.fingerprint = fingerprint

    def lookup(self, query, context=""):
        start = perf_counter_ns()
        scope = request_scope(self.fingerprint, context)
        entry = self._store.get_by_key(self.namespace, scope, text_key(query))
        return Lookup(entry=entry, scope=scope, search_ms=(perf_counter_ns() - start) / 1e6)

    def store(self, query, query_id, response, lookup):
        if not response.text.strip():
            return  # an empty answer must never be served again
        self._store.add(
            namespace=self.namespace,
            scope=lookup.scope,
            key=text_key(query),
            query=query,
            source_query_id=query_id,
            response=response.text,
            llm_model=response.model_id,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
        )

    def invalidate(self):
        self._store.clear(self.namespace)
