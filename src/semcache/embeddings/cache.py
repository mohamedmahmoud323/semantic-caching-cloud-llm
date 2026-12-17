"""Reuse embeddings during offline calibration (never used to time requests)."""

import hashlib
import json
from pathlib import Path

import numpy as np


def embed_cached(embedder, texts: list[str], folder: Path | str) -> np.ndarray:
    """Embeddings for `texts`, saved under a key of model, revision, dtype and texts."""
    key = hashlib.sha256(
        json.dumps([embedder.model_id, embedder.revision, embedder.dtype, texts]).encode("utf-8")
    ).hexdigest()[:24]
    path = Path(folder) / f"{key}.npy"
    if path.exists():
        return np.load(path)
    vectors = embedder.encode(texts)
    path.parent.mkdir(parents=True, exist_ok=True)
    np.save(path, vectors)
    return vectors
