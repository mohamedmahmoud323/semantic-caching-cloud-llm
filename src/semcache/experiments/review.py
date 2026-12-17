"""Manual answer-reuse review: the judgement that dataset labels cannot give.

A person reads the new question and the reused answer and writes yes or no in
the `answer_reuse_ok` column.
"""

import csv
import random
from pathlib import Path

from ..metrics.records import JsonlRecorder
from .workload import load_workload


def cell(text: str) -> str:
    """Text for a spreadsheet: a leading =, +, - or @ would be run as a formula."""
    return f" {text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export_review(run_dir: Path, workload_path: Path, size: int = 100, seed: int = 0) -> Path:
    items = {i.query_id: i for i in load_workload(workload_path)}
    hits = [r for r in JsonlRecorder(Path(run_dir) / "requests.jsonl").read() if r.cache_hit]
    chosen = random.Random(seed).sample(hits, min(size, len(hits)))
    path = Path(run_dir) / "review.csv"
    if path.exists():
        raise FileExistsError(f"{path} exists; it may hold judgements")
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["query_id", "question", "cached_question", "cached_answer",
                         "similarity", "answer_reuse_ok"])
        for record in chosen:
            writer.writerow([record.query_id, cell(items[record.query_id].text),
                             cell(items[record.matched_query_id].text), cell(record.answer),
                             record.similarity, ""])
    return path


def summarise_review(path: Path) -> dict:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    marks = [r["answer_reuse_ok"].strip().lower() for r in rows]
    if set(marks) - {"yes", "no", ""}:
        raise ValueError("answer_reuse_ok must be yes, no or blank")
    judged = [m for m in marks if m]
    return {
        "sampled": len(rows),
        "judged": len(judged),
        "reuse_ok": judged.count("yes"),
        "reuse_ok_rate": judged.count("yes") / len(judged) if judged else None,
    }
