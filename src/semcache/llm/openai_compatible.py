"""Any OpenAI-compatible chat completions endpoint (hosted API, vLLM, Ollama).

Verified against a local Ollama server only; see LOCAL_LLM_INTEGRATION_RESULTS.md in the external evidence folder.
"""

from time import perf_counter_ns

import httpx

from .base import LLMError, LLMProvider, LLMResponse, system_prompt


class OpenAICompatibleProvider(LLMProvider):
    name = "openai_compatible"

    def __init__(
        self, model_id, base_url, api_key, temperature, max_tokens, timeout_seconds, client=None
    ):
        self.model_id = model_id
        self.endpoint = base_url.rstrip("/")
        self.url = self.endpoint + "/chat/completions"
        self._api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._client = client or httpx.Client(timeout=timeout_seconds)

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    def health(self) -> tuple[str, str] | None:
        """For a server on this computer: is it running, and does it have the model?

        Remote endpoints are not probed: their health shows on the first real call.
        """
        if not self.is_local:
            return None
        try:
            response = self._client.get(
                self.endpoint + "/models", headers=self._headers(), timeout=2.0
            )
            response.raise_for_status()
            installed = [m["id"] for m in response.json()["data"] or []]
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return "unreachable", (
                f"the local LLM server at {self.endpoint} is not responding; start Ollama"
            )
        if self.model_id not in installed:
            return "model_missing", (
                f"model '{self.model_id}' is not installed; run: ollama pull {self.model_id}"
            )
        return None

    def generate(self, prompt: str, context: str = "") -> LLMResponse:
        body = {
            "model": self.model_id,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt(context)},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            start = perf_counter_ns()
            response = self._client.post(self.url, json=body, headers=self._headers())
            latency_ms = (perf_counter_ns() - start) / 1e6
            response.raise_for_status()
            data = response.json()
            # Missing usage is an error: token counts are never estimated silently.
            usage = data["usage"]
            return LLMResponse(
                text=data["choices"][0]["message"]["content"] or "",
                input_tokens=usage["prompt_tokens"],
                output_tokens=usage["completion_tokens"],
                latency_ms=latency_ms,
                model_id=self.model_id,
                provider=self.name,
                request_id=data.get("id"),
                finish_reason=data["choices"][0].get("finish_reason"),
            )
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            # Never include request headers here: they hold the API key.
            raise LLMError(f"LLM endpoint call failed: {type(exc).__name__}: {exc}") from exc
