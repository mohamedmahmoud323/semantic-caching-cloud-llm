"""Turn collected Sandbox evidence into a summary. Every number comes from the raw files.

    python deploy/sandbox/summarize.py <evidence folder>/docs/cloud-evidence/<date>/server
"""

import csv
import json
import statistics
import sys
from pathlib import Path


def rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def smoke(path):
    return json.loads(path.read_text())["requests"]


def main() -> None:
    root = Path(sys.argv[1])
    out = {"passes": {}}
    for name, path in (("pass1", "instance/smoke.json"), ("pass2", "instance/run2/smoke.json")):
        requests = smoke(root / path)
        table = []
        for r in requests:
            d = r["response"]
            table.append({
                # "http" exists in the web version's smoke.json; "ok" in the command-line version's
                "approach": r["approach"], "case": r["case"], "http": r.get("http"), "ok": r.get("ok"),
                "source": d.get("source"), "wall_ms": r["wall_ms"],
                "total_ms": (d.get("latency_ms") or {}).get("total"),
                "similarity": d.get("similarity"), "tokens": d.get("tokens"),
            })
        out["passes"][name] = table
    llm, hits, rates = [], [], []
    for table in out["passes"].values():
        for r in table:
            if r["source"] == "llm":
                llm.append(r["total_ms"])
            elif r["source"] == "cache":
                hits.append(r["total_ms"])
    for name in ("pass1", "pass2"):
        for r in smoke(root / ("instance/smoke.json" if name == "pass1" else "instance/run2/smoke.json")):
            d = r["response"]
            if d.get("source") == "llm":
                rates.append(d["tokens"]["output"] / (d["latency_ms"]["llm"] / 1000))
    out["llm_ms"] = {"n": len(llm), "median": statistics.median(llm), "min": min(llm), "max": max(llm)}
    out["cache_hit_ms"] = {"n": len(hits), "median": statistics.median(hits), "min": min(hits), "max": max(hits)}
    out["output_tokens_per_s_including_prompt"] = {
        "median": round(statistics.median(rates), 2), "min": round(min(rates), 2), "max": round(max(rates), 2)}
    samples = rows(root / "instance/samples.csv")
    loaded = [s for s in samples if int(s["ollama_rss_mb"] or 0) > 2500]
    busy = [s for s in loaded if int(s["cpu_busy_pct"]) >= 30]
    out["resources_model_loaded"] = {
        "samples": len(loaded),
        **{k: {"median": statistics.median(int(s[k]) for s in loaded),
               "max": max(int(s[k]) for s in loaded)}
           for k in ("used_mb", "swap_used_mb", "ollama_rss_mb", "api_rss_mb", "iowait_pct")},
        "avail_mb_min": min(int(s["avail_mb"]) for s in loaded),
        "cpu_busy_pct_median_while_generating": statistics.median(int(s["cpu_busy_pct"]) for s in busy),
    }
    for f in sorted(root.glob("cloudwatch_*.json")):
        points = json.loads(f.read_text()).get("Datapoints")
        if points:
            out[f.stem] = {"points": len(points), "max": round(max(p["Maximum"] for p in points), 2),
                           "mean_of_averages": round(statistics.mean(p["Average"] for p in points), 2)}
    (root.parent / "summary.json").write_text(json.dumps(out, indent=2))
    print(json.dumps({k: v for k, v in out.items() if k != "passes"}, indent=1))
    for name, table in out["passes"].items():
        for r in table:
            print(name, r["approach"], r["case"], r["http"] if r["ok"] is None else r["ok"], r["source"],
                  round(r["total_ms"] or 0), r["similarity"] and round(r["similarity"], 3),
                  r["tokens"] and r["tokens"]["output"])


if __name__ == "__main__":
    main()
