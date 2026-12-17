"""Cache scope: which cached answers may be reused for a request."""

import hashlib
import json

from .llm.base import SYSTEM_PROMPT, LLMProvider


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


PROMPT_HASH = _digest(SYSTEM_PROMPT)


def config_fingerprint(llm: LLMProvider, embedder=None) -> str:
    """Hash of everything that changes what an answer (or a similarity score) means."""
    parts = {
        "provider": llm.name,
        "endpoint": llm.endpoint,
        "model": llm.model_id,
        "temperature": float(llm.temperature),
        "max_tokens": int(llm.max_tokens),
        "prompt": PROMPT_HASH,
        "embedding": None if embedder is None else [embedder.model_id, embedder.revision],
    }
    return _digest(json.dumps(parts, sort_keys=True))


def request_scope(fingerprint: str, context: str = "") -> str:
    return _digest(json.dumps([fingerprint, context]))
