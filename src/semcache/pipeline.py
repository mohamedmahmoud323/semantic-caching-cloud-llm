"""The single request path shared by every arm, so that conditions are identical."""

from dataclasses import dataclass
from time import perf_counter_ns

from .cache.base import CacheStrategy
from .fingerprint import PROMPT_HASH, config_fingerprint
from .llm.base import LLMProvider
from .metrics.records import RequestRecord
from .validation import validate_request


@dataclass(frozen=True)
class PipelineResult:
    answer: str
    record: RequestRecord
    matched_question: str | None = None


def handle_query(
    query: str,
    query_id: str,
    run_id: str,
    cache: CacheStrategy,
    llm: LLMProvider,
    context: str = "",
) -> PipelineResult:
    """Look up; on a miss call the LLM and store its answer. Measures what happened.

    `total_ms` is the time to have the answer ready, so it excludes the store step.
    """
    validate_request(query, context)
    if cache.fingerprint is not None and cache.fingerprint != config_fingerprint(
        llm, cache.embedder
    ):
        raise ValueError("cache was built for a different model or prompt configuration")

    start = perf_counter_ns()
    lookup = cache.lookup(query, context)
    response = None if lookup.hit else llm.generate(query, context)
    total_ms = (perf_counter_ns() - start) / 1e6
    if response is not None:
        cache.store(query, query_id, response, lookup)

    entry = lookup.entry
    answer = entry.response if entry else response.text
    record = RequestRecord(
        run_id=run_id,
        query_id=query_id,
        arm=cache.name,
        cache_hit=lookup.hit,
        llm_called=response is not None,
        provider=llm.name,
        model_id=llm.model_id,
        prompt_hash=PROMPT_HASH,
        input_tokens=response.input_tokens if response else 0,
        output_tokens=response.output_tokens if response else 0,
        saved_input_tokens=entry.input_tokens if entry else 0,
        saved_output_tokens=entry.output_tokens if entry else 0,
        similarity=lookup.similarity,
        threshold=lookup.threshold,
        matched_entry_id=entry.id if entry else None,
        matched_query_id=entry.source_query_id if entry else None,
        embed_ms=lookup.embed_ms,
        search_ms=lookup.search_ms,
        llm_ms=response.latency_ms if response else None,
        total_ms=total_ms,
        answer=answer,
        finish_reason=response.finish_reason if response else None,
    )
    return PipelineResult(answer, record, entry.query if entry else None)
