from abc import ABC, abstractmethod
from dataclasses import dataclass
from urllib.parse import urlparse

# Identical for every experimental arm; its hash is logged with each request.
SYSTEM_PROMPT = "You are a helpful assistant. Answer the question concisely and accurately."


# A server on these hosts runs on this computer: no API key and no per-token price.
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


class LLMError(RuntimeError):
    """The provider call failed or returned an unusable response."""


class ProviderNotConfigured(LLMError):
    """No LLM provider is configured, or its settings are incomplete."""


@dataclass(frozen=True)
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    model_id: str
    provider: str
    request_id: str | None = None
    # Why generation ended: "stop" (the model finished), "length" (cut off at the token
    # limit), another provider value unchanged, or None if the provider did not say.
    finish_reason: str | None = None


class LLMProvider(ABC):
    """One blocking completion per call, with real token usage and latency.

    Providers never retry, so measured latency and call counts stay honest.
    """

    name: str
    model_id: str
    is_test_double: bool = False
    # Part of the cache scope: answers are only reused under an identical set.
    temperature: float = 0.0
    max_tokens: int = 512
    endpoint: str = ""

    @property
    def is_local(self) -> bool:
        return urlparse(self.endpoint).hostname in LOCAL_HOSTS

    def health(self) -> tuple[str, str] | None:
        """(state, explanation) if the provider is known to be unusable. Never generates."""
        return None

    @abstractmethod
    def generate(self, prompt: str, context: str = "") -> LLMResponse:
        """Return the model's answer to `prompt` under SYSTEM_PROMPT and `context`."""


def system_prompt(context: str = "") -> str:
    return SYSTEM_PROMPT if not context else f"{SYSTEM_PROMPT}\n\nContext:\n{context}"
