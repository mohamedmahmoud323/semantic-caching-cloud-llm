"""Blind review sheets for the human team members, and scoring of what they wrote.

Two sheets per member, the same items in the same order, every judgement left blank:
  reuse_<member>.csv   is the cached answer acceptable for the new question?
  limits_<member>.csv  is an answer complete and free of factual errors?
Which approach, score, dataset label or token limit produced an item is kept in
key_*.csv, which reviewers must not open. Nothing here judges anything itself.
"""

import csv
import json
import random
from pathlib import Path

from ..metrics.records import JsonlRecorder
from .review import cell
from .workload import load_workload

YES_NO = ("yes", "no", "unsure")
SHEETS = {
    "reuse": (("new_question", "cached_question", "cached_answer"),
              ("reuse_ok", "factual_problem")),
    "limits": (("question", "answer"), ("complete", "factual_problem")),
}


def reuse_items(run_dirs: list[Path], workload_path: Path, size: int, seed: int) -> list[dict]:
    """`size` cache hits per run, drawn at random; identical cases are shown once."""
    questions = {i.query_id: i.text for i in load_workload(workload_path)}
    items: dict[tuple, dict] = {}
    for run_dir in run_dirs:
        records = JsonlRecorder(Path(run_dir) / "requests.jsonl").read()
        hits = [r for r in records if r.cache_hit]
        for record in random.Random(seed).sample(hits, min(size, len(hits))):
            key = (record.query_id, record.matched_query_id, record.answer)
            item = items.setdefault(key, {
                "shown": (questions[record.query_id], questions[record.matched_query_id],
                          record.answer),
                "hidden": [],
            })
            item["hidden"].append({
                "arm": record.arm, "similarity": record.similarity,
                "labelled_duplicate": record.question_match_correct,
            })
    return list(items.values())


def limit_items(answers_path: Path, questions: int, seed: int) -> list[dict]:
    """The answers of `questions` questions under every token limit of the study."""
    with open(answers_path, encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    chosen = set(random.Random(seed).sample(sorted({r["query_id"] for r in rows}), questions))
    return [
        {"shown": (r["question"], r["answer"]),
         "hidden": [{"limit": r["limit"], "finish_reason": r["finish_reason"]}]}
        for r in rows if r["query_id"] in chosen
    ]


def write_sheets(folder: Path, kind: str, items: list[dict], members: list[str], seed: int) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    shown, judged = SHEETS[kind]
    items = random.Random(seed).sample(items, len(items))  # arms and limits interleaved
    ids = [f"{kind[0].upper()}{n:03d}" for n in range(1, len(items) + 1)]
    for member in members:
        path = folder / f"{kind}_{member}.csv"
        if path.exists():
            raise FileExistsError(f"{path} exists; it may hold judgements")
        _write(path, ["item", *shown, *judged, "comment"], [
            [i, *map(cell, item["shown"]), *[""] * (len(judged) + 1)]
            for i, item in zip(ids, items)
        ])
    hidden = [{"item": i} | entry for i, item in zip(ids, items) for entry in item["hidden"]]
    _write(folder / f"key_{kind}.csv", list(hidden[0]), [list(h.values()) for h in hidden])


def _write(path: Path, header: list, rows: list) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def fleiss_kappa(ratings: list[list[str]]) -> float | None:
    """Agreement beyond chance; every item needs the same number (>= 2) of ratings."""
    if not ratings or len(ratings[0]) < 2:
        return None
    n = len(ratings[0])
    agreement = sum(
        (sum(r.count(c) ** 2 for c in set(r)) - n) / (n * (n - 1)) for r in ratings
    ) / len(ratings)
    every = [v for r in ratings for v in r]
    chance = sum((every.count(c) / len(every)) ** 2 for c in set(every))
    return None if chance == 1 else (agreement - chance) / (1 - chance)


def score(folder: Path, kind: str) -> dict:
    """Rates per approach or limit and agreement, from the sheets members filled in."""
    folder = Path(folder)
    _, judged = SHEETS[kind]
    sheets = {}
    for path in sorted(folder.glob(f"{kind}_*.csv")):
        rows = {r["item"]: {q: r[q].strip().lower() for q in judged} for r in _read(path)}
        bad = {v for row in rows.values() for v in row.values()} - {"", *YES_NO}
        if bad:
            raise ValueError(f"{path.name}: answers must be yes, no, unsure or blank, not {bad}")
        if any(v for row in rows.values() for v in row.values()):
            sheets[path.stem.removeprefix(f"{kind}_")] = rows
    if not sheets:
        raise ValueError(f"no {kind} sheet in {folder} has been filled in")

    group_of = "arm" if kind == "reuse" else "limit"
    groups: dict[str, list[str]] = {}
    for row in _read(folder / f"key_{kind}.csv"):
        groups.setdefault(row[group_of], []).append(row["item"])

    result = {"kind": kind, "reviewers": sorted(sheets), "questions": {}}
    for question in judged:
        per_group = {}
        for name, items in groups.items():
            marks = [s[i][question] for s in sheets.values() for i in items if s[i][question]]
            per_group[name] = {
                "items": len(items), "judgements": len(marks),
                **{f"share_{v}": marks.count(v) / len(marks) if marks else None for v in YES_NO},
            }
        complete = [
            [s[i][question] for s in sheets.values()]
            for i in next(iter(sheets.values()))
            if all(s[i][question] for s in sheets.values())
        ]
        result["questions"][question] = {
            "by_group": per_group,
            "items_rated_by_everyone": len(complete),
            "fleiss_kappa": fleiss_kappa(complete),
        }
    return result
