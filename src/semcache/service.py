"""Application logic behind the command-line demo: real caches, real pipeline, real measurements.

Each approach has its own cache namespace, so their caches fill independently.
Without a configured LLM provider, queries are refused; nothing is substituted.
"""

import logging
import threading
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

import boto3

from .calibration.loader import CalibrationUnavailable, load_calibration
from .config import Settings
from .embeddings.sentence_transformer import SentenceTransformerEmbedder
from .experiments.runner import ARMS, FIXED_THRESHOLD, build_cache
from .llm import LLMError, ProviderNotConfigured, create_provider
from .llm.base import LOCAL_HOSTS
from .logging_setup import log_event
from .metrics.cost import llm_cost_usd, load_prices
from .metrics.records import JsonlRecorder, summarise
from .pipeline import handle_query
from .storage.sqlite_store import SQLiteStore
from .validation import validate_request

APPROACHES = {
    "no_cache": ("No caching", "Every question goes to the LLM."),
    "exact_match": ("Exact match", "Reuses an answer only for the identical normalised text."),
    "semantic_fixed": (
        "Fixed-threshold semantic", "Reuses when cosine similarity reaches the fixed 0.80."
    ),
    "semantic_calibrated": (
        "Calibrated semantic (proposed)",
        "Reuses when cosine similarity reaches the threshold chosen on calibration data.",
    ),
}


class Unavailable(RuntimeError):
    """Something needed for this request is not configured or not loaded."""


def namespace(approach: str) -> str:
    return f"app-{approach}"


class CacheService:
    def __init__(self, settings: Settings, llm=None, embedder=None, allow_test_double=False):
        if llm is not None and llm.is_test_double and not allow_test_double:
            raise ValueError("a test double cannot serve the application")
        self.settings = settings
        self.llm = llm
        self.llm_problem = None
        self.llm_last_call: str | None = None  # "ok" or an error type
        self.embedder = embedder
        self.embedder_problem = None
        self.store = None
        self.threshold = None
        self.calibration_problem = None
        self._caches = {}
        self._cache_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self.session_started = datetime.now(timezone.utc)
        self.session_records: list = []  # requests answered since this service was created

    # start and stop

    def start(self) -> None:
        self.store = SQLiteStore(self.settings.db_path)
        self.prices = load_prices(self.settings.pricing_path)
        self.recorder = JsonlRecorder(self.settings.app_log_path)
        self.recorder.repair()
        self._start_llm()
        self._start_embedder()
        try:
            self.threshold = float(load_calibration(self.settings)["threshold"])
        except CalibrationUnavailable as exc:
            self.calibration_problem = str(exc)
        log_event("service_started", llm=self.llm_state(),
                  embedder_loaded=self.embedder_problem is None)

    def _start_llm(self) -> None:
        if self.llm is not None:
            return
        try:
            self.llm = create_provider(self.settings)
        except ProviderNotConfigured as exc:
            self.llm_problem = ("not_configured", str(exc))
            return
        missing = self._missing_credentials()
        if missing:
            self.llm_problem = ("missing_credentials", missing)

    def _missing_credentials(self) -> str | None:
        """Local check only; it does not prove the credentials work."""
        if self.settings.llm_provider == "bedrock":
            session = boto3.Session(region_name=self.settings.aws_region)
            if session.get_credentials() is None:
                return "no AWS credentials found by boto3"
        elif not self.settings.llm_api_key.get_secret_value():
            host = urlparse(self.settings.llm_base_url).hostname
            if host not in LOCAL_HOSTS:
                return "SEMCACHE_LLM_API_KEY is empty"
        return None

    def _start_embedder(self) -> None:
        """Load and warm up now, so model loading never counts as request latency."""
        try:
            if self.embedder is None:
                self.embedder = SentenceTransformerEmbedder(
                    self.settings.embedding_model, self.settings.embedding_revision,
                    cache_dir=self.settings.model_cache_dir, local_files_only=True,
                )
            self.embedder.encode(["warm up"])
        except Exception as exc:  # any load failure leaves the other approaches usable
            self.embedder_problem = (
                f"embedding model not loaded ({type(exc).__name__}); "
                "run scripts/download_model.py"
            )
            log_event("embedder_failed", logging.ERROR, error=type(exc).__name__)

    def stop(self) -> None:
        if self.store is not None:
            self.store.close()

    # status

    def llm_state(self) -> str:
        if self.llm_problem:
            return self.llm_problem[0]
        if self.llm_last_call is None:
            return "configured_unverified"
        return "verified" if self.llm_last_call == "ok" else "error"

    def _approach_problem(self, approach: str) -> str | None:
        if approach.startswith("semantic_") and self.embedder_problem:
            return self.embedder_problem
        if approach == "semantic_calibrated" and self.threshold is None:
            return self.calibration_problem
        return None

    def _threshold(self, approach: str) -> float | None:
        return {"semantic_fixed": FIXED_THRESHOLD, "semantic_calibrated": self.threshold}.get(
            approach
        )

    def status(self) -> dict:
        problem = self.llm_problem or (self.llm.health() if self.llm else None)
        ready = self.llm is not None and problem is None
        model = self.llm.model_id if self.llm else None  # none in use: nothing to name
        price = self.prices.get(model)
        return {
            "llm": {
                "state": problem[0] if problem else self.llm_state(),
                "ready": ready,
                "provider": self.llm.name if self.llm else self.settings.llm_provider,
                "model": model or None,
                "endpoint": (self.llm.endpoint or None) if self.llm else None,
                "detail": problem[1] if problem else (
                    f"last call failed: {self.llm_last_call}"
                    if self.llm_last_call not in (None, "ok") else None
                ),
                "temperature": self.settings.llm_temperature,
                "max_tokens": self.settings.llm_max_tokens,
                "test_double": bool(self.llm and self.llm.is_test_double),
            },
            "price": None if price is None else vars(price),
            "embedding": {
                "model": self.settings.embedding_model,
                "revision": self.settings.embedding_revision,
                "loaded": self.embedder_problem is None,
                "detail": self.embedder_problem,
            },
            "approaches": [
                {
                    "id": approach,
                    "label": APPROACHES[approach][0],
                    "description": APPROACHES[approach][1],
                    "threshold": self._threshold(approach),
                    "caches": approach != "no_cache",
                    "available": self._approach_problem(approach) is None,
                    "reason": self._approach_problem(approach),
                }
                for approach in ARMS
            ],
        }

    # queries

    def _cache(self, approach: str):
        with self._cache_lock:
            if approach not in self._caches:
                embedder = self.embedder if approach.startswith("semantic_") else None
                self._caches[approach] = build_cache(
                    approach, self._threshold(approach), self.store, namespace(approach),
                    self.llm, embedder,
                )
            return self._caches[approach]

    def query(self, query: str, approach: str, context: str = "") -> dict:
        validate_request(query, context)
        if self.llm is None or self.llm_problem:
            raise Unavailable(
                f"no usable LLM provider ({self.llm_problem[0]}): {self.llm_problem[1]}"
            )
        problem = self._approach_problem(approach)
        if problem:
            raise Unavailable(problem)
        cache = self._cache(approach)
        query_id = f"app-{uuid.uuid4().hex}"
        try:
            result = handle_query(query, query_id, "app", cache, self.llm, context)
        except LLMError as exc:
            cause = type(exc.__cause__ or exc).__name__
            self.llm_last_call = cause
            log_event("llm_call_failed", logging.ERROR, approach=approach, error=cause)
            raise
        record = result.record
        if record.llm_called:
            self.llm_last_call = "ok"
        with self._log_lock:
            self.recorder.write(record)
            self.session_records.append(record)
        log_event(
            "query", approach=approach, cache_hit=record.cache_hit,
            llm_called=record.llm_called, input_tokens=record.input_tokens,
            output_tokens=record.output_tokens, total_ms=round(record.total_ms, 3),
        )
        cost, avoided, note = self._costs([record])
        return {
            "answer": result.answer,
            "approach": approach,
            "source": "cache" if record.cache_hit else "llm",
            "cache_hit": record.cache_hit,
            "similarity": record.similarity,
            "threshold": record.threshold,
            "matched_question": result.matched_question,
            "matched_entry_id": record.matched_entry_id,
            "latency_ms": {
                "total": record.total_ms, "embedding": record.embed_ms,
                "search": record.search_ms, "llm": record.llm_ms,
            },
            "tokens": {
                "input": record.input_tokens, "output": record.output_tokens,
                "reused_input": record.saved_input_tokens,
                "reused_output": record.saved_output_tokens,
            },
            "finish_reason": record.finish_reason,
            # True: the model stopped at the token limit. None: unknown (cache hit, or the
            # reply carried no stop reason); the store does not keep it with an entry.
            "truncated": None if record.finish_reason is None else record.finish_reason == "length",
            "cost_usd": cost,
            "estimated_avoided_cost_usd": avoided,
            "cost_note": note,
            "provider": record.provider,
            "model": record.model_id,
            "test_double": self.llm.is_test_double,
        }

    def _costs(self, records) -> tuple[float | None, float | None, str | None]:
        """(spent, estimated avoided, why unavailable). Unverified prices give None."""
        spent = avoided = 0.0
        for record in records:
            price = self.prices.get(record.model_id)
            if price is None and self.llm is not None and self.llm.is_local:
                return None, None, (
                    "local inference has no per-token API charge, and computing cost "
                    "is not measured"
                )
            if price is None or not price.verified:
                return None, None, f"no verified price for model '{record.model_id}'"
            spent += llm_cost_usd(record.input_tokens, record.output_tokens, price)
            avoided += llm_cost_usd(
                record.saved_input_tokens, record.saved_output_tokens, price
            )
        return spent, avoided, None

    # cache management

    def _namespace_of(self, approach: str) -> str:
        if approach == "no_cache":
            raise ValueError("the no-caching approach holds no entries")
        return namespace(approach)

    def reset(self, approach) -> int:
        name = self._namespace_of(approach)
        count = self.store.search(name, limit=0)[1]
        cache = self._caches.get(approach)
        if cache is not None:
            cache.invalidate()
        else:
            self.store.clear(name)
        log_event("cache_reset", approach=approach, removed=count)
        return count

    # session statistics

    def analytics(self) -> dict:
        """This session's traffic only (the persistent log may also hold earlier sessions).

        Correctness cannot be assessed: live questions have no labels.
        """
        with self._log_lock:
            records = list(self.session_records)

        def describe(group):
            if not group:
                return None
            summary = summarise(group)
            for key in ("incorrect_hits", "incorrect_hit_rate", "hit_precision"):
                summary[key] = None
            spent, avoided, note = self._costs(group)
            return summary | {
                "llm_cost_usd": spent, "estimated_avoided_cost_usd": avoided, "cost_note": note,
            }

        return {
            "total": describe(records),
            "by_approach": {
                a: describe([r for r in records if r.arm == a])
                for a in ARMS if any(r.arm == a for r in records)
            },
        }
