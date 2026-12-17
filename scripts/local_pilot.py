"""LOCAL DEVELOPMENT PILOT: all four approaches on one calibration stream, real local model.

    python scripts/local_pilot.py --requests 200

Needs a running local model server configured in .env. Not a cloud or final result: it uses
the calibration split, on which the calibrated threshold was also chosen.
"""

import argparse
import ctypes
import json
import shutil
import subprocess
import time
from urllib.parse import urlparse

import httpx
from _bootstrap import ROOT

from semcache.calibration.loader import calibrated_threshold
from semcache.config import Settings
from semcache.embeddings.sentence_transformer import SentenceTransformerEmbedder
from semcache.experiments import ARMS, RunConfig, load_workload, run_experiment
from semcache.experiments.compare import compare_runs
from semcache.experiments.review import export_review
from semcache.llm import create_provider
from semcache.metrics import load_prices

LABEL = "LOCAL DEVELOPMENT PILOT - not a cloud or final experiment"


def on_ac_power() -> bool | None:
    class Status(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_byte), ("rest", ctypes.c_byte * 11)]

    status = Status()
    if not hasattr(ctypes, "windll") or not ctypes.windll.kernel32.GetSystemPowerStatus(
        ctypes.byref(status)
    ):
        return None
    return {0: False, 1: True}.get(status.ac)


def gpu() -> str:
    try:
        return subprocess.run(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "no NVIDIA GPU reported"


def cold_and_warm(llm, root: str, texts: list[str]) -> dict:
    """Unload the model, time the first answer, then time answers with it loaded."""
    httpx.post(f"{root}/api/generate", json={"model": llm.model_id, "keep_alive": 0},
               timeout=60).raise_for_status()
    for _ in range(60):
        if not httpx.get(f"{root}/api/ps", timeout=10).json()["models"]:
            break
        time.sleep(0.5)
    else:
        raise SystemExit("the model did not unload")
    cold = llm.generate(texts[0]).latency_ms
    warm = [llm.generate(text).latency_ms for text in texts[1:6]]
    return {"cold_first_request_ms": cold, "warm_requests_ms": warm}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--seed", type=int, default=1, choices=(1, 2, 3))
    parser.add_argument("--review", type=int, default=30, help="hits to review per semantic arm")
    args = parser.parse_args()

    settings = Settings()
    llm = create_provider(settings)
    if not llm.is_local:
        raise SystemExit("this pilot is for a model on this computer")
    if problem := llm.health():
        raise SystemExit(problem[1])
    url = urlparse(llm.endpoint)
    root = f"{url.scheme}://{url.netloc}"
    workload = ROOT / "data" / "processed" / "calibration" / f"workload_seed{args.seed}.jsonl"
    items = load_workload(workload)
    embedder = SentenceTransformerEmbedder(
        settings.embedding_model, settings.embedding_revision,
        cache_dir=settings.model_cache_dir, local_files_only=True,
    )

    environment = {
        "label": LABEL, "model": llm.model_id, "workload": workload.name,
        "requests_per_arm": args.requests, "temperature": llm.temperature,
        "max_tokens": llm.max_tokens, "gpu": gpu(), "on_ac_power_at_start": on_ac_power(),
        "ollama_version": httpx.get(f"{root}/api/version", timeout=10).json()["version"],
        "cold_and_warm": cold_and_warm(llm, root, [i.text for i in items[:6]]),
    }
    loaded = httpx.get(f"{root}/api/ps", timeout=10).json()["models"][0]
    environment |= {"model_digest": loaded["digest"],
                    "gpu_share_of_model": loaded["size_vram"] / loaded["size"]}

    # Named after the output limit: results made with another limit are never overwritten.
    tag = f"t{llm.max_tokens}"
    out = settings.results_dir / f"local-pilot-{tag}-comparison"
    docs = ROOT / "docs" / f"local-pilot-{tag}"
    if out.exists() or docs.exists():
        raise SystemExit(f"{out} or {docs} exists; move them away to repeat this pilot")
    run_dirs = []
    for arm in ARMS:
        llm.generate("Reply with one word: ready.")  # keep the model loaded; not recorded
        config = RunConfig(
            run_id=f"local-pilot-s{args.seed}-{tag}-{arm}", arm=arm, workload_path=workload,
            output_dir=settings.results_dir, limit=args.requests,
            threshold=calibrated_threshold(settings) if arm == "semantic_calibrated" else None,
        )
        metadata = run_experiment(config, llm, load_prices(settings.pricing_path), embedder)
        run_dirs.append(settings.results_dir / config.run_id)
        print(arm, json.dumps(metadata["summary"]))
    environment["on_ac_power_at_end"] = on_ac_power()

    compare_runs(run_dirs, out)
    (out / "environment.json").write_text(json.dumps(environment, indent=2) + "\n",
                                          encoding="utf-8")
    for run_dir in run_dirs:
        if "semantic" in run_dir.name:
            export_review(run_dir, workload, size=args.review)

    # Figures only: request logs hold dataset questions and stay in the ignored results/.
    shutil.copytree(out, docs)
    for run_dir in run_dirs:
        shutil.copy(run_dir / "metadata.json", docs / f"{run_dir.name}.metadata.json")
    print(json.dumps(environment, indent=2))


if __name__ == "__main__":
    main()
