"""Tables of the final held-out run, computed only from the collected raw files.

    python deploy/sandbox/final_report.py <evidence folder>/docs/cloud-evidence/2026-12-14/final

Reads <folder>/session*/ and writes <folder>/final_results.json and FINAL_RESULTS_TABLES.md.
It stops if a run is incomplete or a real-model hit disagrees with the model-free replay.
Folders whose name ends in _contaminated, and preliminary runs, are never read.
"""

import csv
import json
import re
import statistics as st
import sys
from datetime import datetime, timezone
from pathlib import Path

ARMS = ("no_cache", "exact_match", "semantic_fixed", "semantic_calibrated")
NAMES = {"no_cache": "No Cache", "exact_match": "Exact Cache",
         "semantic_fixed": "Fixed 0.80", "semantic_calibrated": "Calibrated 0.96"}
N = 50


def when(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def percentile(values, q):
    values = sorted(values)
    k = (len(values) - 1) * q
    low = int(k)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (k - low)


def windows(session):
    """{arm: (start, end)} from the job log, and the machine's CPU name."""
    log = (session / "instance/final.log").read_text("utf-8", "replace")
    starts = {a: when(t) for t, a in re.findall(r"== (\S+Z) start (\w+)", log)}
    ends = {a: when(t) for t, a in re.findall(r"== (\S+Z) end (\w+)", log)}
    machine = next(session.glob("final/machine_session*.txt"), None)
    texts = [p.read_text("utf-8", "replace") for p in sorted(session.glob("final/machine_session*.txt"))]
    cpu = None
    number = re.search(r"(\d)$", session.name)
    wanted = session / f"final/machine_session{number.group(1)}.txt" if number else machine
    if wanted and wanted.exists():
        found = re.search(r"Model name:\s*(.+)", wanted.read_text("utf-8", "replace"))
        cpu = found.group(1).strip() if found else None
    assert texts, f"no machine file in {session}"
    return {a: (starts[a], ends.get(a)) for a in starts}, cpu


def resources(session, start, end):
    with open(session / "instance/samples.csv", newline="") as f:
        rows = [r for r in csv.DictReader(f) if start <= when(r["utc"]) <= end]
    out = {"samples": len(rows)}
    for key in ("cpu_busy_pct", "iowait_pct", "used_mb", "avail_mb", "swap_used_mb",
                "ollama_rss_mb", "api_rss_mb"):
        values = [float(r[key] or 0) for r in rows]
        out[key] = {"median": st.median(values), "min": min(values), "max": max(values)}
    return out


def main() -> None:
    root = Path(sys.argv[1])
    sessions = sorted(p for p in root.glob("session*") if p.is_dir())
    decisions_dir = root / "session1/final/decisions"
    replay = json.loads((decisions_dir / "decisions_test.json").read_text())
    per_request = json.loads((decisions_dir / "decisions_test_first50.json").read_text())

    arms = {}
    for arm in ARMS:
        # the latest session that holds a complete run of this approach
        for session in reversed(sessions):
            run = session / f"final/final-n{N}-{arm}"
            # skip copies restored from an earlier session: the job log shows who ran it
            if arm in windows(session)[0] and (run / "metadata.json").exists():
                meta = json.loads((run / "metadata.json").read_text())
                if meta["status"] == "complete":
                    break
        else:
            raise SystemExit(f"no complete run of {arm}")
        requests = [json.loads(x) for x in (run / "requests.jsonl").read_text("utf-8").splitlines()]
        assert len(requests) == N and meta["split"] == "test" and meta["evidence"], arm
        # cross-check every request with the model-free replay
        for record, (query_id, hit, correct) in zip(requests, per_request[f"seed1/{arm}"], strict=True):
            if record["query_id"] != query_id or record["cache_hit"] != hit or (
                    hit and record["question_match_correct"] != correct):
                raise SystemExit(f"{arm}: real run and replay disagree at {query_id}")

        # sessions in which this approach ran (more than one if it was resumed)
        parts = []
        for s in sessions:
            spans, cpu = windows(s)
            if arm in spans:
                start, end = spans[arm]
                log = s / f"final/final-n{N}-{arm}/requests.jsonl"
                done = len(log.read_text("utf-8").splitlines()) if log.exists() else 0
                parts.append({"session": s.name, "cpu": cpu, "start": str(start), "end": str(end),
                              "requests_logged_by_end_of_session": done,
                              "resources": resources(s, start, end or start)})

        misses = [r for r in requests if r["llm_called"]]
        hits = [r for r in requests if r["cache_hit"]]
        total = [r["total_ms"] for r in requests]
        output = sum(r["output_tokens"] for r in requests)
        arms[arm] = {
            "session": run.parent.parent.name,
            "threshold": meta["threshold"],
            "requests": N,
            "hits": len(hits),
            "incorrect_hits": sum(r["question_match_correct"] is False for r in hits),
            "model_calls": len(misses),
            "failed_attempts": sum(r["failed_attempts"] for r in requests),
            "latency_s": {"mean": st.mean(total) / 1000, "median": st.median(total) / 1000,
                          "p95": percentile(total, 0.95) / 1000},
            "hit_latency_ms_median": st.median(r["total_ms"] for r in hits) if hits else None,
            "miss_latency_s_median": st.median(r["total_ms"] for r in misses) / 1000,
            "input_tokens": sum(r["input_tokens"] for r in requests),
            "output_tokens": output,
            "saved_input_tokens": sum(r["saved_input_tokens"] for r in requests),
            "saved_output_tokens": sum(r["saved_output_tokens"] for r in requests),
            "truncated_at_512": sum(r["output_tokens"] >= 512 for r in misses),
            "ms_per_output_token": sum(r["llm_ms"] for r in misses) / output,
            "model_seconds": sum(total) / 1000,
            "instance_usd_estimate": sum(total) / 1000 / 3600 * meta["infra_usd_per_hour"],
            "parts": parts,
            "config": {k: meta[k] for k in (
                "model", "temperature", "max_tokens", "prompt_hash", "workload_sha256",
                "provider", "endpoint", "python", "platform", "libraries")},
        }

    base = arms["no_cache"]
    for a in arms.values():
        a["estimated_saving_vs_no_cache"] = 1 - a["instance_usd_estimate"] / base["instance_usd_estimate"]
    same = {json.dumps({k: v for k, v in a["config"].items() if k != "platform"}, sort_keys=True)
            for a in arms.values()}
    if len(same) != 1:
        raise SystemExit("the approaches did not run with the same configuration")

    summary = {}
    for arm in ARMS:
        rows = sorted((r for r in replay if r["arm"] == arm), key=lambda r: r["seed"])
        summary[arm] = {
            key: {"per_stream": [r[key] for r in rows], "mean": st.mean(r[key] for r in rows)}
            for key in ("hits", "incorrect_hits", "hit_rate", "incorrect_hit_rate")}
    # Derived, not measured: the approaches ran on different instances, so compare the same
    # requests with No Cache's own timings and token counts (one machine for all of them).
    def records(arm):
        path = root / arms[arm]["session"] / f"final/final-n{N}-{arm}/requests.jsonl"
        return [json.loads(x) for x in path.read_text("utf-8").splitlines()]

    base_rows = records("no_cache")
    for arm in ARMS:
        rows = records(arm)
        assert [r["query_id"] for r in rows] == [r["query_id"] for r in base_rows], arm
        hit = [i for i, r in enumerate(rows) if r["cache_hit"]]
        miss = [i for i, r in enumerate(rows) if r["llm_called"]]
        arms[arm]["derived"] = {
            "no_cache_time_share_of_hit_requests": sum(base_rows[i]["total_ms"] for i in hit)
            / sum(r["total_ms"] for r in base_rows),
            "no_cache_output_token_share_of_hit_requests": sum(base_rows[i]["output_tokens"] for i in hit)
            / sum(r["output_tokens"] for r in base_rows),
            "model_time_on_misses_vs_no_cache": sum(rows[i]["llm_ms"] for i in miss)
            / sum(base_rows[i]["llm_ms"] for i in miss),
            "misses_with_identical_answer": sum(rows[i]["answer"] == base_rows[i]["answer"] for i in miss),
            "misses": len(miss),
        }
    (root / "final_results.json").write_text(json.dumps(
        {"model_free_full_streams": summary, "real_model_first_50": arms}, indent=2))

    lines = ["## Model-free replay, held-out test split (3 streams x 2,000 requests)", "",
             "| Approach | Hit rate, mean (range) | Incorrect-reuse rate, mean (range) |",
             "|---|---|---|"]
    for arm in ARMS:
        h, i = summary[arm]["hit_rate"], summary[arm]["incorrect_hit_rate"]
        lines.append(f"| {NAMES[arm]} | {h['mean']:.1%} ({min(h['per_stream']):.1%} to "
                     f"{max(h['per_stream']):.1%}) | {i['mean']:.2%} ({min(i['per_stream']):.2%} to "
                     f"{max(i['per_stream']):.2%}) |")
    lines += ["", f"## Real model, first {N} requests of test stream 1", "",
              "| Approach | Session | Hits (incorrect) | Model calls | Latency mean / median / P95 "
              "| Tokens in / out | Tokens saved in / out | Instance cost estimate | Saving |",
              "|---|---|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        a = arms[arm]
        lines.append(
            f"| {NAMES[arm]} | {a['session'][-1]} | {a['hits']} ({a['incorrect_hits']}) | "
            f"{a['model_calls']} | {a['latency_s']['mean']:.1f} / {a['latency_s']['median']:.1f} / "
            f"{a['latency_s']['p95']:.1f} s | {a['input_tokens']} / {a['output_tokens']} | "
            f"{a['saved_input_tokens']} / {a['saved_output_tokens']} | "
            f"{a['instance_usd_estimate']:.4f} USD | {a['estimated_saving_vs_no_cache']:.0%} |")
    lines += ["", "## Machines and resources while each approach ran", "",
              "| Approach | Session, CPU | ms per output token | Hit latency, median | "
              "CPU busy median | RAM used max | RAM available min | Swap used max |",
              "|---|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        a = arms[arm]
        for part in a["parts"]:
            r = part["resources"]
            hit = a["hit_latency_ms_median"]
            lines.append(
                f"| {NAMES[arm]} | {part['session'][-1]}, {part['cpu']} | "
                f"{a['ms_per_output_token']:.0f} | {'none' if hit is None else f'{hit:.0f} ms'} | "
                f"{r['cpu_busy_pct']['median']:.0f}% | {r['used_mb']['max']:.0f} MB | "
                f"{r['avail_mb']['min']:.0f} MB | {r['swap_used_mb']['max']:.0f} MB |")
    lines += ["", "The measured latency, cost and saving columns above compare different instances.", "",
              "## Derived comparison on one machine (not measured)", "",
              "Uses only the No Cache run's timings and tokens for the requests each cache served.", "",
              "| Approach | No Cache time spent on those requests | No Cache output tokens on those requests "
              "| Model time on misses, this run / No Cache | Misses with the identical answer |",
              "|---|---|---|---|---|"]
    for arm in ARMS[1:]:
        d = arms[arm]["derived"]
        lines.append(f"| {NAMES[arm]} | {d['no_cache_time_share_of_hit_requests']:.1%} | "
                     f"{d['no_cache_output_token_share_of_hit_requests']:.1%} | "
                     f"{d['model_time_on_misses_vs_no_cache']:.3f} | "
                     f"{d['misses_with_identical_answer']} of {d['misses']} |")
    (root / "FINAL_RESULTS_TABLES.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
