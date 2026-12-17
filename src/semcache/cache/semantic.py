"""Semantic cache, used by arm A2 (fixed threshold) and A3 (calibrated threshold).

A2 and A3 are this same class; only `threshold` and `name` differ.
"""

import threading
from time import perf_counter_ns

from ..embeddings.base import Embedder
from ..fingerprint import request_scope
from ..search.faiss_index import VectorIndex
from ..storage.sqlite_store import SQLiteStore
from .base import CacheStrategy, Lookup
from .exact import text_key


def is_hit(similarity: float, threshold: float) -> bool:
    """The single hit rule, shared with calibration. The boundary counts as a hit."""
    return similarity >= threshold


class SemanticCache(CacheStrategy):
    def __init__(
        self,
        store: SQLiteStore,
        embedder: Embedder,
        threshold: float,
        namespace: str,
        fingerprint: str,
        name: str = "semantic",
    ):
        if not -1.0 <= threshold <= 1.0:
            raise ValueError("cosine threshold must be within [-1, 1]")
        self._store = store
        self.embedder = embedder
        self.threshold = threshold
        self.namespace = namespace
        self.fingerprint = fingerprint
        self.name = name
        self._indexes: dict[str, VectorIndex] = {}  # one per scope
        self._lock = threading.RLock()

    def _index(self, scope: str, dim: int) -> VectorIndex:
        """Index for a scope, rebuilt from SQLite the first time it is needed."""
        index = self._indexes.get(scope)
        if index is None:
            index = VectorIndex(dim)
            entries = [
                e for e in self._store.entries(self.namespace, scope)
                if e.embedding is not None and e.embedding_model == self._embedding_id
            ]
            if entries:
                index.add([e.id for e in entries], [e.embedding for e in entries])
            self._indexes[scope] = index
        return index

    @property
    def _embedding_id(self) -> str:
        return f"{self.embedder.model_id}@{self.embedder.revision}"

    def lookup(self, query, context=""):
        """Embed, take the nearest entry in this scope, hit if score >= threshold."""
        scope = request_scope(self.fingerprint, context)
        start = perf_counter_ns()
        # A question longer than the model's window would be compared by its beginning
        # only, so two different questions could score 1.0. It is never reused or stored.
        fits = getattr(self.embedder, "fits", None)
        if fits is not None and not fits(query):
            return Lookup(
                threshold=self.threshold, scope=scope,
                embed_ms=(perf_counter_ns() - start) / 1e6,
            )
        vector = self.embedder.encode([query])[0]
        embed_ms = (perf_counter_ns() - start) / 1e6

        start = perf_counter_ns()
        entry, similarity = None, None
        with self._lock:
            index = self._index(scope, vector.shape[0])
            for entry_id, score in index.search(vector):
                candidate = self._store.get(entry_id)
                if candidate is None:  # deleted behind our back: drop it, report a miss
                    index.remove([entry_id])
                    continue
                similarity = score
                if (
                    is_hit(score, self.threshold)
                    and candidate.namespace == self.namespace
                    and candidate.scope == scope
                ):
                    entry = candidate
        search_ms = (perf_counter_ns() - start) / 1e6
        return Lookup(
            entry=entry, similarity=similarity, threshold=self.threshold,
            embed_ms=embed_ms, search_ms=search_ms, scope=scope, embedding=vector,
        )

    def store(self, query, query_id, response, lookup):
        """Persist the answer with its embedding and add it to the vector index."""
        if not response.text.strip() or lookup.embedding is None:
            return  # no empty answer, and no question that could not be embedded whole
        vector = lookup.embedding
        key = text_key(query)
        with self._lock:
            index = self._index(lookup.scope, vector.shape[0])
            if self._store.get_by_key(self.namespace, lookup.scope, key) is not None:
                return  # first answer wins; it is already indexed
            entry_id = self._store.add(
                namespace=self.namespace,
                scope=lookup.scope,
                key=key,
                query=query,
                source_query_id=query_id,
                response=response.text,
                llm_model=response.model_id,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                embedding=vector,
                embedding_model=self._embedding_id,
            )
            index.add([entry_id], [vector])

    def invalidate(self):
        with self._lock:
            self._store.clear(self.namespace)
            self._indexes.clear()

    def invalidate_entry(self, entry_id: int) -> None:
        with self._lock:
            entry = self._store.get(entry_id)
            if entry is None or entry.namespace != self.namespace:
                return
            self._store.delete(entry_id)
            if entry.scope in self._indexes:
                self._indexes[entry.scope].remove([entry_id])
