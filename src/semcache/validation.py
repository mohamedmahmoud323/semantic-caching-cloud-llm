MAX_QUERY_CHARS = 4000
MAX_CONTEXT_CHARS = 20000


def validate_request(query: str, context: str = "") -> None:
    """Reject input that must not reach the embedder, cache or LLM."""
    if not isinstance(query, str) or not isinstance(context, str):
        raise ValueError("query and context must be strings")
    if not query.strip():
        raise ValueError("query is empty")
    if len(query) > MAX_QUERY_CHARS:
        raise ValueError(f"query exceeds {MAX_QUERY_CHARS} characters")
    if len(context) > MAX_CONTEXT_CHARS:
        raise ValueError(f"context exceeds {MAX_CONTEXT_CHARS} characters")
