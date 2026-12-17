"""Imports, configuration, health check and module contracts."""

import importlib
import pkgutil

import pytest

import semcache
from semcache.config import PROJECT_ROOT, Settings

MODULES = [m.name for m in pkgutil.walk_packages(semcache.__path__, "semcache.")]


@pytest.mark.parametrize("module", MODULES)
def test_module_imports(module):
    importlib.import_module(module)


def test_defaults_need_no_credentials():
    settings = Settings()
    assert settings.llm_provider == "none"
    assert settings.llm_api_key.get_secret_value() == ""


def test_environment_overrides_and_secret_is_masked(monkeypatch):
    monkeypatch.setenv("SEMCACHE_LLM_MAX_TOKENS", "64")
    monkeypatch.setenv("SEMCACHE_LLM_API_KEY", "not-a-real-key")
    settings = Settings()
    assert settings.llm_max_tokens == 64
    assert "not-a-real-key" not in repr(settings)


def test_invalid_provider_is_rejected(monkeypatch):
    monkeypatch.setenv("SEMCACHE_LLM_PROVIDER", "something-else")
    with pytest.raises(ValueError):
        Settings()


def test_env_example_matches_settings(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", PROJECT_ROOT / ".env.example")
    settings = Settings()  # the example is the Ollama configuration the experiments used
    assert (settings.llm_provider, settings.llm_model) == ("openai_compatible", "qwen3:4b-instruct")
    assert settings.llm_base_url == "http://127.0.0.1:11434/v1"
    assert (settings.llm_temperature, settings.llm_max_tokens) == (0.0, 512)
    for line in (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        name = line.lstrip("# ").split("=")[0]
        if name.startswith("SEMCACHE_") and "=" in line:
            assert name.removeprefix("SEMCACHE_").lower() in Settings.model_fields, name


def test_the_service_starts_with_local_storage_only(tmp_path):
    from semcache.service import CacheService

    service = CacheService(Settings(db_path=tmp_path / "h.db", app_log_path=tmp_path / "a.jsonl"))
    service.start()
    try:
        assert service.store.ping() is True
        assert service.status()["llm"]["state"] == "not_configured"
    finally:
        service.stop()
