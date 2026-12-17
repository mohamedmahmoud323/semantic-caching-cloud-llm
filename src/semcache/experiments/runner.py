"""Replay one workload through one arm, sequentially, recording every request.

Run folder:  requests.jsonl (raw log, one line per request, also the checkpoint)
             metadata.json  (configuration, status, summary)
             summary.csv    (one row)
             cache.db       (this run's cache only)

Fairness: every run starts with an empty cache and replays the file in order.
"""

import csv
import json
import platform
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from ..cache import ExactMatchCache, NoCache, SemanticCache
from ..config import PROJECT_ROOT
from ..fingerprint import PROMPT_HASH, config_fingerprint
from ..llm.base import LLMError, LLMProvider, LLMResponse
from ..metrics.cost import ModelPrice, llm_cost_usd
from ..metrics.records import JsonlRecorder, summarise
from ..pipeline import handle_query
from ..storage.sqlite_store import SQLiteStore
from .workload import file_sha256, load_workload

ARMS = ("no_cache", "exact_match", "semantic_fixed", "semantic_calibrated")
FIXED_THRESHOLD = 0.80  # arm A2: set before any data was seen; never tuned

# Settings that must be identical to resume a run.
_RESUME_KEYS = (
    "arm", "threshold", "workload_sha256", "provider", "endpoint", "model", "temperature",
    "max_tokens", "prompt_hash", "embedding_model", "embedding_revision", "workload_requests",
)


@dataclass(frozen=True)
class RunConfig:
    run_id: str
    arm: str
    workload_path: Path
    output_dir: Path
    threshold: float | None = None
    infra_usd_per_hour: float | None = None  # None: infrastructure cost is not reported
    infra_price_source: str = ""
    max_attempts: int = 3
    retry_wait_seconds: float = 2.0
    limit: int | None = None  # replay only the first N requests (pilots); never a selection


def check_runnable(llm: LLMProvider, prices: dict[str, ModelPrice]) -> None:
    """Refuse to produce evidence from a test double or an unverified price.

    A model served on this computer has no per-token price: its cost stays unreported.
    """
    if llm.is_test_double:
        raise ValueError("test doubles must never produce experimental results")
    price = prices.get(llm.model_id)
    if price is None and llm.is_local:
        return
    if price is None or not price.verified:
        raise ValueError(f"no verified price for model '{llm.model_id}' in config/pricing.toml")


def resolve_threshold(arm: str, threshold: float | None) -> float | None:
    if arm not in ARMS:
        raise ValueError(f"unknown arm '{arm}'")
    if arm == "semantic_calibrated":
        if threshold is None:
            raise ValueError("semantic_calibrated needs the calibrated threshold")
        return threshold
    if threshold is not None:
        raise ValueError(f"arm '{arm}' takes no threshold")
    return FIXED_THRESHOLD if arm == "semantic_fixed" else None


def workload_split(items) -> str:
    """"calibration", "test" or "other", from the query ids."""
    prefixes = {i.query_id.split("-")[0] for i in items}
    return prefixes.pop() if prefixes in ({"calibration"}, {"test"}) else "other"


def build_cache(arm, threshold, store, namespace, llm, embedder):
    if arm == "no_cache":
        return NoCache()
    if arm == "exact_match":
        return ExactMatchCache(store, namespace, config_fingerprint(llm))
    if embedder is None:
        raise ValueError(f"arm '{arm}' needs an embedder")
    return SemanticCache(
        store, embedder, threshold, namespace, config_fingerprint(llm, embedder), name=arm
    )


def run_experiment(
    config: RunConfig,
    llm: LLMProvider,
    prices: dict[str, ModelPrice],
    embedder=None,
    *,
    development: bool = False,
    final_evaluation: bool = False,
    resume: bool = False,
) -> dict:
    """Run or resume one arm and return its metadata, including the summary.

    `development` allows a test double or unverified price; such a run is marked
    `evidence: false` and may not be written under results/.
    """
    if not development:
        check_runnable(llm, prices)
    price = prices.get(llm.model_id)
    evidence = not development and not llm.is_test_double
    run_dir = Path(config.output_dir) / config.run_id
    if not evidence and run_dir.resolve().is_relative_to(PROJECT_ROOT / "results"):
        raise ValueError("development runs may not be written under results/")

    threshold = resolve_threshold(config.arm, config.threshold)
    if config.limit is not None and config.limit <= 0:
        raise ValueError("limit must be positive")
    items = load_workload(config.workload_path)[: config.limit]
    if not items:
        raise ValueError("workload is empty")
    if not final_evaluation and any(i.query_id.startswith("test-") for i in items):
        raise ValueError("the test split is reserved for the final evaluation")
    semantic = config.arm.startswith("semantic_")
    if semantic and embedder is None:
        raise ValueError(f"arm '{config.arm}' needs an embedder")

    metadata = {
        "run_id": config.run_id,
        "arm": config.arm,
        "threshold": threshold,
        "evidence": evidence,
        "local": llm.is_local,  # ran against a model on this computer, not in the cloud
        "status": "incomplete",
        "workload": Path(config.workload_path).name,
        "split": workload_split(items),
        "workload_sha256": file_sha256(config.workload_path),
        "workload_requests": len(items),
        "provider": llm.name,
        "endpoint": llm.endpoint,
        "model": llm.model_id,
        "temperature": llm.temperature,
        "max_tokens": llm.max_tokens,
        "prompt_hash": PROMPT_HASH,
        "embedding_model": embedder.model_id if semantic else None,
        "embedding_revision": embedder.revision if semantic else None,
        "price": None if price is None else vars(price),
        "infra_usd_per_hour": config.infra_usd_per_hour,
        "infra_price_source": config.infra_price_source,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "libraries": {n: version(n) for n in
                      ("faiss-cpu", "numpy", "sentence-transformers", "torch", "boto3", "httpx")},
        "started": datetime.now(timezone.utc).isoformat(),
        "wall_seconds": 0.0,
    }

    recorder = JsonlRecorder(run_dir / "requests.jsonl")
    metadata_path = run_dir / "metadata.json"
    if resume:
        previous = json.loads(metadata_path.read_text(encoding="utf-8"))
        changed = [k for k in _RESUME_KEYS if previous[k] != metadata[k]]
        if changed:
            raise ValueError(f"cannot resume, configuration changed: {changed}")
        metadata["started"] = previous["started"]
        metadata["wall_seconds"] = previous["wall_seconds"]
        recorder.repair()
    elif recorder.path.exists() or metadata_path.exists():
        raise FileExistsError(f"{run_dir} already holds a run; use resume or a new run id")

    done = recorder.read() if recorder.path.exists() else []
    if [r.query_id for r in done] != [i.query_id for i in items[: len(done)]]:
        raise ValueError("the log does not match the start of this workload")

    if semantic:
        embedder.encode(["warm up"])  # model loading must not count as request latency
    store = SQLiteStore(run_dir / "cache.db")
    try:
        cache = build_cache(config.arm, threshold, store, config.run_id, llm, embedder)
        cache.invalidate()
        _replay_log(cache, items, done, llm)
        _write_json(metadata_path, metadata)

        cluster_of = {i.query_id: i.cluster_id for i in items}
        started = time.perf_counter()
        base = metadata["wall_seconds"]
        try:
            for item in items[len(done):]:
                record = _request(item, config, cache, llm)
                if record.cache_hit:
                    record.question_match_correct = (
                        cluster_of[record.matched_query_id] == item.cluster_id
                    )
                recorder.write(record)
                done.append(record)
            metadata["status"] = "complete"
        finally:
            metadata["wall_seconds"] = base + time.perf_counter() - started
            metadata["finished"] = datetime.now(timezone.utc).isoformat()
            if done:
                metadata["summary"] = _summary(done, price, metadata["wall_seconds"], config)
            _write_json(metadata_path, metadata)
    finally:
        store.close()

    row = {k: metadata[k] for k in ("run_id", "arm", "threshold", "evidence", "workload")}
    row |= metadata["summary"]
    with open(run_dir / "summary.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=row)
        writer.writeheader()
        writer.writerow(row)
    return metadata


def _request(item, config, cache, llm):
    """One request with bounded retries; a persistent failure stops the run."""
    failed = 0
    while True:
        try:
            record = handle_query(item.text, item.query_id, config.run_id, cache, llm).record
            record.failed_attempts = failed
            return record
        except LLMError:
            failed += 1
            if failed >= config.max_attempts:
                raise  # skipping would give this arm a different cache history
            time.sleep(config.retry_wait_seconds * failed)


def _replay_log(cache, items, done, llm) -> None:
    """Rebuild cache contents from the log, without calling the LLM."""
    for item, record in zip(items, done):
        lookup = cache.lookup(item.text)
        if lookup.hit != record.cache_hit:
            raise ValueError(f"cache replay diverged at {item.query_id}")
        if record.llm_called:
            response = LLMResponse(
                record.answer, record.input_tokens, record.output_tokens,
                record.llm_ms or 0.0, llm.model_id, llm.name,
            )
            cache.store(item.text, item.query_id, response, lookup)


def _summary(records, price, wall_seconds, config) -> dict:
    summary = summarise(records)
    llm_cost = None if price is None else llm_cost_usd(
        summary["input_tokens"], summary["output_tokens"], price
    )
    infra = None
    if config.infra_usd_per_hour is not None:
        infra = wall_seconds / 3600 * config.infra_usd_per_hour
    return summary | {
        "wall_seconds": wall_seconds,
        "llm_cost_usd": llm_cost,
        "infra_cost_usd": infra,
        "total_cost_usd": None if llm_cost is None or infra is None else llm_cost + infra,
    }


def _write_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
