"""One record per request, written as JSON lines; all results derive from these.

Two different judgements are kept apart:
  question_match_correct  the matched question is in the same duplicate cluster
                          (from dataset labels; a proxy)
  answer_reuse_ok         a person judged the reused answer acceptable
                          (manual review of a sample)
Both stay None until assessed. None is never counted as correct or incorrect.

`saved_*_tokens` are the tokens of the original call that produced a reused
answer. Headline savings compare measured costs between arms instead.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np


@dataclass
class RequestRecord:
    run_id: str
    query_id: str
    arm: str
    cache_hit: bool
    llm_called: bool
    provider: str
    model_id: str
    prompt_hash: str
    input_tokens: int
    output_tokens: int
    saved_input_tokens: int
    saved_output_tokens: int
    total_ms: float
    similarity: float | None = None
    threshold: float | None = None
    matched_entry_id: int | None = None
    matched_query_id: str | None = None
    embed_ms: float | None = None
    search_ms: float | None = None
    llm_ms: float | None = None
    question_match_correct: bool | None = None
    answer_reuse_ok: bool | None = None
    answer: str = ""
    failed_attempts: int = 0
    finish_reason: str | None = None  # of this request's LLM call; None on a cache hit


class JsonlRecorder:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, record: RequestRecord) -> None:
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(asdict(record)) + "\n")

    def read(self) -> list[RequestRecord]:
        with self.path.open(encoding="utf-8") as handle:
            return [RequestRecord(**json.loads(line)) for line in handle if line.strip()]

    def repair(self) -> None:
        """Drop a final line left incomplete by an interrupted write."""
        if not self.path.exists():
            return
        data = self.path.read_bytes()
        if data and not data.endswith(b"\n"):
            self.path.write_bytes(data[: data.rfind(b"\n") + 1])


def _stats(values: list[float]) -> tuple[float | None, float | None, float | None]:
    if not values:
        return None, None, None
    array = np.array(values)
    return float(array.mean()), float(np.percentile(array, 50)), float(np.percentile(array, 95))


def summarise(records: list[RequestRecord]) -> dict:
    """Aggregate one run. Correctness rates are None unless every hit was assessed."""
    if not records:
        raise ValueError("no records to summarise")
    total = len(records)
    hits = [r for r in records if r.cache_hit]
    assessed = [r for r in hits if r.question_match_correct is not None]
    complete = len(assessed) == len(hits)
    incorrect = sum(not r.question_match_correct for r in assessed)
    summary = {
        "requests": total,
        "hits": len(hits),
        "misses": total - len(hits),
        "hit_rate": len(hits) / total,
        "hits_assessed": len(assessed),
        "incorrect_hits": incorrect if complete else None,
        "incorrect_hit_rate": incorrect / total if complete else None,
        "hit_precision": (len(hits) - incorrect) / len(hits) if complete and hits else None,
        "llm_calls": sum(r.llm_called for r in records),
        "failed_llm_attempts": sum(r.failed_attempts for r in records),
        "input_tokens": sum(r.input_tokens for r in records),
        "output_tokens": sum(r.output_tokens for r in records),
    }
    # Unknown (old logs, or a provider that gives no reason) is never counted as complete.
    reasons = [r.finish_reason for r in records if r.llm_called]
    summary["truncated_llm_answers"] = None if None in reasons else reasons.count("length")
    for label, values in (
        ("latency", [r.total_ms for r in records]),
        ("embed", [r.embed_ms for r in records if r.embed_ms is not None]),
        ("search", [r.search_ms for r in records if r.search_ms is not None]),
        ("llm", [r.llm_ms for r in records if r.llm_ms is not None]),
    ):
        mean, median, p95 = _stats(values)
        summary |= {f"{label}_ms_mean": mean, f"{label}_ms_p50": median, f"{label}_ms_p95": p95}
    return summary
