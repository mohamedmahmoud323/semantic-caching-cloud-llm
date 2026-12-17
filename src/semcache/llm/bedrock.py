"""Amazon Bedrock through the Converse API. Not yet verified against live AWS."""

from time import perf_counter_ns

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .base import LLMError, LLMProvider, LLMResponse, system_prompt


# Converse stop reasons, in the words used for every provider.
_FINISH = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length"}


class BedrockProvider(LLMProvider):
    name = "bedrock"

    def __init__(self, model_id, region, temperature, max_tokens, timeout_seconds, client=None):
        self.model_id = model_id
        self.region = region
        self.endpoint = region
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout_seconds = timeout_seconds
        self._client = client

    @property
    def client(self):
        # Created on first use, so importing and configuring need no credentials.
        if self._client is None:
            self._client = boto3.client(
                "bedrock-runtime",
                region_name=self.region,
                config=Config(
                    read_timeout=self.timeout_seconds,
                    retries={"total_max_attempts": 1},
                ),
            )
        return self._client

    def generate(self, prompt: str, context: str = "") -> LLMResponse:
        try:
            client = self.client
            start = perf_counter_ns()
            response = client.converse(
                modelId=self.model_id,
                system=[{"text": system_prompt(context)}],
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"temperature": self.temperature, "maxTokens": self.max_tokens},
            )
            latency_ms = (perf_counter_ns() - start) / 1e6
            text = "".join(
                block.get("text", "") for block in response["output"]["message"]["content"]
            )
            usage = response["usage"]
            stop = response.get("stopReason")
            return LLMResponse(
                text=text,
                input_tokens=usage["inputTokens"],
                output_tokens=usage["outputTokens"],
                latency_ms=latency_ms,
                model_id=self.model_id,
                provider=self.name,
                request_id=response.get("ResponseMetadata", {}).get("RequestId"),
                finish_reason=_FINISH.get(stop, stop),
            )
        except (BotoCoreError, ClientError, KeyError) as exc:
            raise LLMError(f"Bedrock call failed: {type(exc).__name__}: {exc}") from exc
