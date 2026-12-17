"""Run one experimental arm with the configured real LLM provider.

    python scripts/run_experiment.py --arm no_cache --run-id a0-s1 \
        --workload data/processed/test/workload_seed1.jsonl --final-evaluation

Needs SEMCACHE_LLM_PROVIDER, a model and a verified price in config/pricing.toml.
"""

import argparse
import json
from pathlib import Path

from _bootstrap import ROOT

from semcache.calibration.loader import CalibrationUnavailable, calibrated_threshold
from semcache.config import Settings
from semcache.embeddings.sentence_transformer import SentenceTransformerEmbedder
from semcache.experiments import ARMS, RunConfig, file_sha256, run_experiment
from semcache.llm import ProviderNotConfigured, create_provider
from semcache.metrics import load_prices


def check_against_manifest(workload: Path) -> None:
    manifest = json.loads((ROOT / "docs" / "dataset" / "manifest.json").read_text("utf-8"))
    name = f"{workload.parent.name}/{workload.name}"
    if manifest["files_sha256"].get(name) != file_sha256(workload):
        raise SystemExit(f"{name} does not match the dataset manifest")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--arm", required=True, choices=ARMS)
    parser.add_argument("--workload", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "results")
    parser.add_argument("--final-evaluation", action="store_true",
                        help="required to read a test-split workload")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, help="replay only the first N requests (pilot)")
    parser.add_argument("--infra-usd-per-hour", type=float)
    parser.add_argument("--infra-price-source", default="")
    args = parser.parse_args(argv)

    settings = Settings()
    try:
        llm = create_provider(settings)
    except ProviderNotConfigured as exc:
        raise SystemExit(f"no LLM provider: {exc}")
    check_against_manifest(args.workload.resolve())
    embedder = None
    if args.arm.startswith("semantic_"):
        embedder = SentenceTransformerEmbedder(
            settings.embedding_model, settings.embedding_revision,
            cache_dir=settings.model_cache_dir, local_files_only=True,
        )
    threshold = None
    if args.arm == "semantic_calibrated":
        try:
            threshold = calibrated_threshold(settings)
        except CalibrationUnavailable as exc:
            raise SystemExit(str(exc))
    config = RunConfig(
        run_id=args.run_id,
        arm=args.arm,
        workload_path=args.workload,
        output_dir=args.out,
        threshold=threshold,
        infra_usd_per_hour=args.infra_usd_per_hour,
        infra_price_source=args.infra_price_source,
        limit=args.limit,
    )
    metadata = run_experiment(
        config, llm, load_prices(settings.pricing_path), embedder,
        final_evaluation=args.final_evaluation, resume=args.resume,
    )
    print(json.dumps(metadata["summary"], indent=2))


if __name__ == "__main__":
    main()
