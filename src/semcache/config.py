"""Configuration from environment variables and an optional local .env file.

AWS credentials are deliberately not settings: boto3 reads them from its default
credential chain (instance role on EC2, or ~/.aws/credentials locally).
"""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SEMCACHE_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    db_path: Path = PROJECT_ROOT / "var" / "cache.db"
    pricing_path: Path = PROJECT_ROOT / "config" / "pricing.toml"
    calibration_path: Path = PROJECT_ROOT / "docs" / "calibration" / "calibration.json"
    dataset_manifest_path: Path = PROJECT_ROOT / "docs" / "dataset" / "manifest.json"
    results_dir: Path = PROJECT_ROOT / "results"
    app_log_path: Path = PROJECT_ROOT / "var" / "app_requests.jsonl"
    log_file: Path | None = None  # JSON application log, e.g. for the CloudWatch agent

    # Pinned revision; fetch once with scripts/download_model.py.
    embedding_model: str = "ibm-granite/granite-embedding-30m-english"
    embedding_revision: str = "9b5b096411652ec1189c68fcfb90d0a82c5b45af"

    model_cache_dir: Path = PROJECT_ROOT / "models" / "hf"

    llm_provider: Literal["none", "bedrock", "openai_compatible"] = "none"
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")
    aws_region: str = "us-east-1"
    llm_temperature: float = Field(0.0, ge=0.0, le=2.0)
    # 512: smallest tested limit at which 95% of answers finished (docs/token-limit-study).
    llm_max_tokens: int = Field(512, gt=0)
    llm_timeout_seconds: float = Field(60.0, gt=0)
