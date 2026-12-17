"""Caching strategies, all behind one interface."""

from ..text import normalise
from .base import CacheStrategy, Lookup
from .exact import ExactMatchCache
from .no_cache import NoCache
from .semantic import SemanticCache, is_hit

__all__ = [
    "CacheStrategy", "ExactMatchCache", "Lookup", "NoCache", "SemanticCache", "is_hit",
    "normalise",
]
