"""Secrets and addresses only; behavior comes from the agent (which reads thea.config)."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    agent_url: str = "http://127.0.0.1:8000"  # not localhost: Windows tries ::1 first and stalls
    thea_api_token: SecretStr | None = None
    elevenlabs_api_key: SecretStr | None = None
    huggingface_token: SecretStr | None = None  # pyannote model download
    snapcast_host: str = "localhost"
    # Set a room name and this computer's microphone and speakers become that room's.
    voice_room: str | None = None
    voice_microphone: str | None = None  # part of the device's name; empty = the system default
    voice_speaker: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
