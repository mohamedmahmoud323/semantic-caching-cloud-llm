from pathlib import Path

import numpy as np


class SentenceTransformerEmbedder:
    """CPU sentence-transformers model, pinned to a revision and loaded lazily.

    With `local_files_only` False, the first load downloads missing files.
    """

    dtype = "float32"  # changes the vectors, so it is part of embedding cache keys

    def __init__(
        self,
        model_id: str,
        revision: str,
        device: str = "cpu",
        cache_dir: Path | str | None = None,
        local_files_only: bool = False,
    ):
        self.model_id = model_id
        self.revision = revision
        self.device = device
        self.cache_dir = None if cache_dir is None else str(cache_dir)
        self.local_files_only = local_files_only
        self._model = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def load(self):
        if self._model is None:
            # Imported here: it pulls in torch, which the no-cache and exact-match approaches never need.
            import torch
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(
                self.model_id,
                revision=self.revision,
                device=self.device,
                cache_folder=self.cache_dir,
                local_files_only=self.local_files_only,
                # The checkpoint is stored as bfloat16, which is very slow on many CPUs.
                model_kwargs={"dtype": torch.float32},
            )
        return self._model

    def fits(self, text: str) -> bool:
        """False if the model would silently ignore the end of `text`."""
        model = self.load()
        tokens = model.tokenizer(text, truncation=False, verbose=False)["input_ids"]
        return len(tokens) <= model.max_seq_length

    def encode(self, texts: list[str]) -> np.ndarray:
        vectors = self.load().encode(
            texts, batch_size=64, normalize_embeddings=True, convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32)
