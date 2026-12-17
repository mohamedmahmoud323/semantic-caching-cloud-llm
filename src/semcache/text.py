import unicodedata


def normalise(text: str) -> str:
    """Unicode NFKC, case-folded, with runs of whitespace collapsed."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())
