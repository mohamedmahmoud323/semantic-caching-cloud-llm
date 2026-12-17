"""Request/response contract tests. No network call and no real credentials.

They check the code against the documented API shapes, not a live service.
"""

import json

import boto3
import httpx
import pytest
from botocore.stub import Stubber

from semcache.config import Settings
from semcache.llm import LLMError, ProviderNotConfigured, create_provider
from semcache.llm.base import SYSTEM_PROMPT
from semcache.llm.bedrock import BedrockProvider
from semcache.llm.openai_compatible import OpenAICompatibleProvider


def test_factory_requires_configuration():
    with pytest.raises(ProviderNotConfigured):
        create_provider(Settings())
    with pytest.raises(ProviderNotConfigured):
        create_provider(Settings(llm_provider="bedrock"))
    with pytest.raises(ProviderNotConfigured):
        create_provider(Settings(llm_provider="openai_compatible", llm_model="m"))


def test_factory_builds_both_providers_without_credentials():
    assert create_provider(Settings(llm_provider="bedrock", llm_model="m")).name == "bedrock"
    other = create_provider(Settings(
        llm_provider="openai_compatible", llm_model="m", llm_base_url="http://localhost:1/v1"
    ))
    assert other.name == "openai_compatible"


def test_bedrock_converse_contract():
    client = boto3.client(
        "bedrock-runtime", region_name="us-east-1",
        aws_access_key_id="test", aws_secret_access_key="test",
    )
    provider = BedrockProvider("amazon.nova-micro-v1:0", "us-east-1", 0.0, 50, 10, client=client)
    with Stubber(client) as stub:
        stub.add_response(
            "converse",
            {
                "output": {"message": {"role": "assistant", "content": [{"text": "hi"}]}},
                "stopReason": "end_turn",
                "usage": {"inputTokens": 7, "outputTokens": 2, "totalTokens": 9},
                "metrics": {"latencyMs": 1},
            },
            {
                "modelId": "amazon.nova-micro-v1:0",
                "system": [{"text": SYSTEM_PROMPT}],
                "messages": [{"role": "user", "content": [{"text": "hello"}]}],
                "inferenceConfig": {"temperature": 0.0, "maxTokens": 50},
            },
        )
        stub.add_client_error("converse", "AccessDeniedException")
        response = provider.generate("hello")
        with pytest.raises(LLMError):
            provider.generate("hello")
    assert (response.text, response.input_tokens, response.output_tokens) == ("hi", 7, 2)


def _openai_provider(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatibleProvider("m", "http://llm.test/v1/", "k", 0.0, 50, 10, client=client)


def test_openai_compatible_contract():
    def handler(request):
        assert str(request.url) == "http://llm.test/v1/chat/completions"
        assert json.loads(request.content)["max_tokens"] == 50
        return httpx.Response(200, json={
            "id": "x",
            "choices": [{"message": {"content": "hi"}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 2},
        })

    response = _openai_provider(handler).generate("hello")
    assert (response.text, response.input_tokens, response.output_tokens) == ("hi", 7, 2)


@pytest.mark.parametrize("reply", [
    httpx.Response(500),
    httpx.Response(200, json={"choices": [{"message": {"content": "no usage"}}]}),
])
def test_openai_compatible_errors(reply):
    with pytest.raises(LLMError):
        _openai_provider(lambda request: reply).generate("hello")
