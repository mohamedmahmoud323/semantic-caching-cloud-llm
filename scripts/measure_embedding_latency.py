"""Measure single-question embedding and FAISS search latency on this machine."""

import json
import platform
from pathlib import Path
from time import perf_counter_ns

from _bootstrap import ROOT

import numpy as np
import torch

from semcache.config import Settings
from semcache.embeddings.sentence_transformer import SentenceTransformerEmbedder
from semcache.experiments.workload import load_workload
from semcache.search.faiss_index import VectorIndex

WARMUP, MEASURED = 20, 500
THREADS = [2, None]  # 2 resembles a small cloud VM; None keeps the torch default


def stats(samples):
    return {"mean_ms": float(np.mean(samples)), "p50_ms": float(np.percentile(samples, 50)),
            "p95_ms": float(np.percentile(samples, 95)), "samples": len(samples)}


def main() -> None:
    settings = Settings()
    embedder = SentenceTransformerEmbedder(
        settings.embedding_model, settings.embedding_revision,
        cache_dir=settings.model_cache_dir, local_files_only=True,
    )
    workload = ROOT / "data" / "processed" / "calibration" / "workload_seed1.jsonl"
    texts = [i.text for i in load_workload(workload)][: WARMUP + MEASURED]
    default_threads = torch.get_num_threads()

    report = {
        "where": "LOCAL development machine, not cloud",
        "platform": platform.platform(),
        "processor": platform.processor(),
        "model": embedder.model_id,
        "revision": embedder.revision,
        "dtype": "float32",
        "embedding": {},
    }
    embedder.load()
    for threads in THREADS:
        torch.set_num_threads(threads or default_threads)
        samples, vectors = [], []
        for n, text in enumerate(texts):
            start = perf_counter_ns()
            vector = embedder.encode([text])[0]
            elapsed = (perf_counter_ns() - start) / 1e6
            if n >= WARMUP:
                samples.append(elapsed)
            vectors.append(vector)
        report["embedding"][f"torch_threads_{torch.get_num_threads()}"] = stats(samples)

    matrix = np.stack(vectors)
    report["search"] = {}
    for size in (500, 2000, 10000):
        index = VectorIndex(matrix.shape[1])
        copies = -(-size // len(matrix))
        index.add(list(range(size)), np.tile(matrix, (copies, 1))[:size])
        samples = []
        for vector in matrix[:MEASURED]:
            start = perf_counter_ns()
            index.search(vector)
            samples.append((perf_counter_ns() - start) / 1e6)
        report["search"][f"entries_{size}"] = stats(samples)

    out = ROOT / "docs" / "latency" / "local_embedding_latency.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
