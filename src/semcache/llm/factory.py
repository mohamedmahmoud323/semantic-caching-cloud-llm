from ..config import Settings
from .base import LLMProvider, ProviderNotConfigured


def create_provider(settings: Settings) -> LLMProvider:
    """Build the configured provider. Makes no network call."""
    kind = settings.llm_provider
    if kind == "none":
        raise ProviderNotConfigured("SEMCACHE_LLM_PROVIDER is 'none'")
    if not settings.llm_model:
        raise ProviderNotConfigured("SEMCACHE_LLM_MODEL is required")
    common = {
        "model_id": settings.llm_model,
        "temperature": settings.llm_temperature,
        "max_tokens": settings.llm_max_tokens,
        "timeout_seconds": settings.llm_timeout_seconds,
    }
    if kind == "bedrock":
        from .bedrock import BedrockProvider

        return BedrockProvider(region=settings.aws_region, **common)

    if not settings.llm_base_url:
        raise ProviderNotConfigured("SEMCACHE_LLM_BASE_URL is required")
    from .openai_compatible import OpenAICompatibleProvider

    return OpenAICompatibleProvider(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key.get_secret_value(),
        **common,
    )
