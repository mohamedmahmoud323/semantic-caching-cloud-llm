"""Compare completed runs: CSV tables and graphs, only if conditions are identical."""

import csv
import json
from collections import defaultdict
from pathlib import Path

from ..plots import plot_comparison
from .runner import ARMS

_SAME = ("provider", "endpoint", "model", "temperature", "max_tokens", "prompt_hash", "evidence",
         "workload_requests")
_METRICS = (
    "requests", "hits", "misses", "incorrect_hits", "hit_rate", "incorrect_hit_rate",
    "hit_precision", "llm_calls", "input_tokens", "output_tokens", "latency_ms_mean",
    "latency_ms_p50", "latency_ms_p95", "embed_ms_p50", "search_ms_p50", "llm_cost_usd",
    "infra_cost_usd", "total_cost_usd", "llm_cost_saving", "total_cost_saving",
)


def _saving(value, baseline):
    return None if value is None or not baseline else 1 - value / baseline


def compare_runs(run_dirs: list[Path], out_dir: Path) -> list[dict]:
    """Per-run rows plus a per-arm mean over workloads. Returns the per-arm rows."""
    runs = [json.loads((Path(d) / "metadata.json").read_text(encoding="utf-8"))
            for d in run_dirs]
    if not runs:
        raise ValueError("no runs given")
    if any(r["status"] != "complete" for r in runs):
        raise ValueError("every run must be complete")
    for key in _SAME:
        if len({r[key] for r in runs}) > 1:
            raise ValueError(f"runs differ in '{key}' and cannot be compared")

    by_workload = defaultdict(dict)
    for run in runs:
        arms = by_workload[run["workload_sha256"]]
        if run["arm"] in arms:
            raise ValueError(f"two runs of '{run['arm']}' on the same workload")
        arms[run["arm"]] = run
    if len({frozenset(arms) for arms in by_workload.values()}) > 1:
        raise ValueError("every workload needs the same set of arms")

    per_run = []
    for arms in by_workload.values():
        baseline = arms.get("no_cache", {}).get("summary", {})
        for run in arms.values():
            row = {"arm": run["arm"], "workload": run["workload"], "run_id": run["run_id"],
                   "threshold": run["threshold"], "evidence": run["evidence"]}
            row |= run["summary"]
            for kind in ("llm", "total"):
                row[f"{kind}_cost_saving"] = _saving(
                    row[f"{kind}_cost_usd"], baseline.get(f"{kind}_cost_usd")
                )
            per_run.append(row)

    per_arm = []
    for arm in ARMS:
        rows = [r for r in per_run if r["arm"] == arm]
        if not rows:
            continue
        summary = {"arm": arm, "workloads": len(rows), "evidence": rows[0]["evidence"]}
        for metric in _METRICS:
            values = [r[metric] for r in rows]
            if any(v is None for v in values):
                summary |= {metric: None, f"{metric}_min": None, f"{metric}_max": None}
            else:
                summary |= {metric: sum(values) / len(values),
                            f"{metric}_min": min(values), f"{metric}_max": max(values)}
        per_arm.append(summary)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(out_dir / "comparison_by_run.csv", per_run)
    _write_csv(out_dir / "comparison.csv", per_arm)
    note = f"Mean of {len(by_workload)} workload(s)."
    if all(r.get("local") for r in runs):
        note = "LOCAL DEVELOPMENT PILOT - NOT A CLOUD OR FINAL RESULT. " + note
    if not runs[0]["evidence"]:
        note = "DEVELOPMENT DATA - NOT EXPERIMENTAL EVIDENCE. " + note
    plot_comparison(per_arm, out_dir, note)
    return per_arm


def _write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
