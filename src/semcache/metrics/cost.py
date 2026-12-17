"""LLM cost from measured token counts and a dated price list."""

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModelPrice:
    input_per_million: float
    output_per_million: float
    source: str
    as_of: str
    verified: bool


def load_prices(path: Path | str) -> dict[str, ModelPrice]:
    with open(path, "rb") as handle:
        data = tomllib.load(handle)
    return {name: ModelPrice(**values) for name, values in data["models"].items()}


def llm_cost_usd(input_tokens: int, output_tokens: int, price: ModelPrice) -> float:
    return (
        input_tokens * price.input_per_million + output_tokens * price.output_per_million
    ) / 1_000_000
