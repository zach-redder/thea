"""Secrets and addresses only; whether the camera is on comes from the agent."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    agent_url: str = "http://127.0.0.1:8000"  # not localhost: Windows tries ::1 first and stalls
    thea_api_token: SecretStr | None = None
    camera_index: int = 0  # which one, if this computer has several


@lru_cache
def get_settings() -> Settings:
    return Settings()
