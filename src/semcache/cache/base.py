from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np

from ..llm.base import LLMResponse
from ..storage.sqlite_store import CacheEntry


@dataclass(frozen=True)
class Lookup:
    """Result of one cache lookup. `entry` is None on a miss."""

    entry: CacheEntry | None = None
    similarity: float | None = None  # best candidate's score, also recorded on a miss
    threshold: float | None = None
    embed_ms: float | None = None
    search_ms: float | None = None
    scope: str | None = None
    embedding: np.ndarray | None = None  # reused by store, so a miss embeds once

    @property
    def hit(self) -> bool:
        return self.entry is not None


class CacheStrategy(ABC):
    """An experimental arm. Arms differ only in these methods."""

    name: str
    fingerprint: str | None = None  # None: the arm never reuses an answer
    embedder = None

    @abstractmethod
    def lookup(self, query: str, context: str = "") -> Lookup: ...

    @abstractmethod
    def store(self, query: str, query_id: str, response: LLMResponse, lookup: Lookup) -> None:
        """Remember an LLM answer produced after the miss described by `lookup`."""

    def invalidate(self) -> None:
        """Forget every answer held by this cache."""
