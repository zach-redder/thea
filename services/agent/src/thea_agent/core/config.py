"""Process settings: secrets and service addresses only.

Behavior (model choice, voice, wake word, DND window, privacy mode) lives in the
thea.config row so it can change at runtime without a redeploy. Don't add
behavioral flags here. See docs/decisions/0008-env-for-secrets-only.md.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from thea_agent.channels.push import VapidKeys
from thea_agent.integrations.keys import ConnectorKeys
from thea_agent.integrations.oauth import AppKeys

# services/agent/src/thea_agent/core/config.py -> repo root
REPO_ROOT = Path(__file__).resolve().parents[5]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    environment: Literal["development", "production", "test"] = "development"
    log_level: str = "INFO"

    # Bearer token every client (web, phone, desktop, other services) must send.
    thea_api_token: SecretStr | None = None
    # Origins allowed to call the API from a browser (the web app, the Tauri webview).
    cors_origins: list[str] = ["http://localhost:3000", "tauri://localhost", "http://tauri.localhost"]

    # 5433 = native dev Postgres (ADR 0011); Docker deployments override via DATABASE_URL.
    database_url: str = "postgresql://thea:thea@localhost:5433/thea"
    redis_url: str = "redis://127.0.0.1:6379/0"  # IPv4: native Garnet does not listen on ::1

    anthropic_api_key: SecretStr | None = None
    voyage_api_key: SecretStr | None = None

    # Integrations (ADR 0008/0009): static secrets here; OAuth tokens go encrypted into the database.
    credential_encryption_key: SecretStr | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    microsoft_client_id: str | None = None
    microsoft_client_secret: SecretStr | None = None
    spotify_client_id: str | None = None
    twitch_client_id: str | None = None
    twitch_client_secret: SecretStr | None = None
    github_token: SecretStr | None = None
    brave_search_api_key: SecretStr | None = None
    google_maps_api_key: SecretStr | None = None
    vercel_token: SecretStr | None = None
    vercel_team_id: str | None = None
    supabase_access_token: SecretStr | None = None
    render_api_key: SecretStr | None = None
    notion_token: SecretStr | None = None
    discord_bot_token: SecretStr | None = None
    garmin_api_key: SecretStr | None = None
    steam_api_key: SecretStr | None = None
    steam_id: str | None = None
    home_assistant_url: str | None = None
    home_assistant_token: SecretStr | None = None
    plaid_client_id: str | None = None
    plaid_secret: SecretStr | None = None
    plaid_url: str = "https://production.plaid.com"  # https://sandbox.plaid.com to try it with fake banks
    # Where the web app is reached; sign-ins come back here (HTTPS unless it's localhost).
    web_base_url: str = "http://localhost:3000"

    # Web Push to phones and browsers; without all three, notifications are simply off.
    vapid_public_key: str | None = None
    vapid_private_key: SecretStr | None = None
    vapid_subject: str | None = None

    # When Zach signed in to this PC. infra/local/thea.ps1 passes it on; it never goes in .env.
    thea_signed_in_at: AwareDatetime | None = None

    # Where transcripts are saved on this machine; empty: Documents/THEA/Transcripts.
    transcripts_dir: Path | None = None

    @field_validator("transcripts_dir", mode="before")
    @classmethod
    def _empty_is_the_default(cls, value: object) -> object:
        return value or None  # Path("") would be whatever folder the agent was started in

    voice_service_url: str = "http://127.0.0.1:8010"  # not localhost: Windows tries ::1 first and stalls
    vision_service_url: str = "http://127.0.0.1:8020"
    home_service_url: str = "http://localhost:8030"

    def connector_keys(self) -> ConnectorKeys:
        def reveal(secret: SecretStr | None) -> str | None:
            return secret.get_secret_value() or None if secret else None

        return ConnectorKeys(
            github=reveal(self.github_token),
            brave=reveal(self.brave_search_api_key),
            google_maps=reveal(self.google_maps_api_key),
            vercel=reveal(self.vercel_token),
            vercel_team=self.vercel_team_id or None,
            supabase=reveal(self.supabase_access_token),
            render=reveal(self.render_api_key),
            notion=reveal(self.notion_token),
            discord=reveal(self.discord_bot_token),
            garmin=reveal(self.garmin_api_key),
            steam=reveal(self.steam_api_key),
            steam_id=self.steam_id or None,
            home_assistant=reveal(self.home_assistant_token),
            home_assistant_url=self.home_assistant_url or None,
            plaid_client_id=self.plaid_client_id or None,
            plaid_secret=reveal(self.plaid_secret),
            plaid_url=self.plaid_url or None,
        )

    def vapid_keys(self) -> VapidKeys | None:
        private = self.vapid_private_key.get_secret_value() if self.vapid_private_key else None
        if not (self.vapid_public_key and private and self.vapid_subject):
            return None
        return VapidKeys(self.vapid_public_key, private, self.vapid_subject)

    def oauth_apps(self) -> dict[str, AppKeys]:
        apps = {
            "google": (self.google_client_id, self.google_client_secret),
            "microsoft": (self.microsoft_client_id, self.microsoft_client_secret),
            "spotify": (self.spotify_client_id, None),
            "twitch": (self.twitch_client_id, self.twitch_client_secret),
        }
        return {
            name: AppKeys(client_id, secret.get_secret_value() if secret else None)
            for name, (client_id, secret) in apps.items()
            if client_id
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
