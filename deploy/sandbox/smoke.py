"""Real end-to-end check on the instance, without a web server. Empties the four app caches first.

    sudo -H -u semcache bash -c 'set -a; . /etc/semcache/semcache.env; set +a; cd /opt/semcache; \
        .venv/bin/python deploy/sandbox/smoke.py /var/log/semcache-evidence [approach ...]'

Questions are written for this check; none come from the dataset. Not an experiment.
Uses the same service and caches as the command-line demo (semcache.cli).
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from semcache.config import Settings  # noqa: E402
from semcache.service import CacheService  # noqa: E402

APPROACHES = ("no_cache", "exact_match", "semantic_fixed", "semantic_calibrated")
CASES = (
    ("first", "How do vaccines protect the body?"),
    ("repeat", "how do vaccines   protect the body?"),
    ("paraphrase", "In what way do vaccines protect our body?"),
    # similarity about 0.89 to the first: above the fixed 0.80, below the calibrated 0.96
    ("related", "How do vaccines protect children from illness?"),
    ("unrelated", "Why does the moon change its shape during a month?"),
)


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    chosen = tuple(sys.argv[2:]) or APPROACHES
    out.mkdir(parents=True, exist_ok=True)
    service = CacheService(Settings())
    service.start()
    results = {"status_before": service.status(), "requests": []}
    try:
        for approach in chosen:
            if approach != "no_cache":
                service.reset(approach)
            for case, question in CASES:
                start = time.perf_counter()
                try:
                    data = service.query(question, approach)
                    row = {"approach": approach, "case": case, "ok": True, "response": data}
                except Exception as exc:  # report the failure and go on
                    data = {"error": type(exc).__name__, "detail": str(exc)[:300]}
                    row = {"approach": approach, "case": case, "ok": False, "response": data}
                row["wall_ms"] = round((time.perf_counter() - start) * 1000, 1)
                results["requests"].append(row)
                (out / "smoke.json").write_text(json.dumps(results, indent=2))
                print(approach, case, row["ok"], f"{row['wall_ms']:.0f}ms",
                      json.dumps({k: v for k, v in data.items() if k != "answer"})[:400],
                      flush=True)
    finally:
        service.stop()


if __name__ == "__main__":
    main()