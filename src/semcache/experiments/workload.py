"""The query stream every arm replays, and the leakage check between splits.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from ..text import normalise


@dataclass(frozen=True)
class WorkloadItem:
    query_id: str
    text: str
    cluster_id: str  # ground truth: used only by the evaluator, never by a cache
    category: str    # unrelated, exact_repeat, paraphrase or hard_negative


def save_workload(items: list[WorkloadItem], path: Path | str) -> str:
    """Write the stream as JSON lines and return its SHA-256, to log with each run."""
    payload = "".join(json.dumps(asdict(item)) + "\n" for item in items).encode("utf-8")
    Path(path).write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def file_sha256(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_workload(path: Path | str) -> list[WorkloadItem]:
    with open(path, encoding="utf-8") as handle:
        return [WorkloadItem(**json.loads(line)) for line in handle if line.strip()]


def assert_no_leakage(calibration: list[WorkloadItem], test: list[WorkloadItem]) -> None:
    """Fail if a duplicate cluster or a normalised question text occurs in both splits."""
    clusters = {i.cluster_id for i in calibration} & {i.cluster_id for i in test}
    texts = {normalise(i.text) for i in calibration} & {normalise(i.text) for i in test}
    if clusters or texts:
        raise ValueError(
            f"calibration/test leakage: {len(clusters)} shared clusters, "
            f"{len(texts)} shared texts"
        )
