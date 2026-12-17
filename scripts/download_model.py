"""Download the pinned embedding model revision into the local model cache."""

import hashlib
from pathlib import Path

from _bootstrap import ROOT  # noqa: F401
from huggingface_hub import snapshot_download

from semcache.config import Settings

# Only what sentence-transformers needs; skips duplicate .bin and .onnx weights.
PATTERNS = ["*.json", "*.txt", "*.safetensors", "README.md", "1_Pooling/*"]


def main() -> None:
    settings = Settings()
    folder = Path(snapshot_download(
        settings.embedding_model,
        revision=settings.embedding_revision,
        cache_dir=settings.model_cache_dir,
        allow_patterns=PATTERNS,
    ))
    print(f"model    : {settings.embedding_model}")
    print(f"revision : {settings.embedding_revision}")
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        print(f"{path.stat().st_size:>12,}  {digest}  {path.relative_to(folder)}")
    card = (folder / "README.md").read_text(encoding="utf-8")
    print("licence  :", next((l for l in card.splitlines() if l.startswith("license:")), "?"))
    print("Quora in model card:", "quora" in card.lower())


if __name__ == "__main__":
    main()
