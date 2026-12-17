from .base import CacheStrategy, Lookup


class NoCache(CacheStrategy):
    """Baseline A0: every query goes to the LLM."""

    name = "no_cache"

    def lookup(self, query, context=""):
        return Lookup()

    def store(self, query, query_id, response, lookup):
        pass
