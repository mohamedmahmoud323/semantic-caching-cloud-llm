"""Exact cosine search: inner product over L2-normalised vectors."""

import faiss
import numpy as np

# Searches here are one vector against a small flat index; OpenMP fan-out makes
# each about 16x slower on the development machine.
faiss.omp_set_num_threads(1)


class VectorIndex:
    """FAISS flat index keyed by SQLite entry ids.

    It holds nothing that is not in SQLite, so it is rebuilt from there on start.
    """

    def __init__(self, dim: int):
        self.dim = dim
        self._index = faiss.IndexIDMap(faiss.IndexFlatIP(dim))

    def __len__(self) -> int:
        return self._index.ntotal

    def _prepare(self, vectors) -> np.ndarray:
        matrix = np.array(vectors, dtype=np.float32, ndmin=2)  # copy: normalised in place
        if matrix.ndim != 2 or matrix.shape[1] != self.dim:
            raise ValueError(f"expected vectors of dimension {self.dim}, got {matrix.shape}")
        if not np.isfinite(matrix).all() or (np.linalg.norm(matrix, axis=1) == 0).any():
            raise ValueError("vectors must be finite and non-zero")
        faiss.normalize_L2(matrix)
        return matrix

    def add(self, ids: list[int], vectors) -> None:
        matrix = self._prepare(vectors)
        if len(ids) != len(matrix):
            raise ValueError("ids and vectors differ in length")
        self._index.add_with_ids(matrix, np.array(ids, dtype=np.int64))

    def remove(self, ids: list[int]) -> None:
        self._index.remove_ids(np.array(ids, dtype=np.int64))

    def search(self, vector, k: int = 1) -> list[tuple[int, float]]:
        """Return up to k (entry id, cosine similarity) pairs, best first."""
        if len(self) == 0:
            return []
        scores, ids = self._index.search(self._prepare(vector), min(k, len(self)))
        return [
            (int(i), float(np.clip(s, -1.0, 1.0)))
            for i, s in zip(ids[0], scores[0])
            if i != -1
        ]
