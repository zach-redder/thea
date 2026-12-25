"""The static keys connectors use (from .env, ADR 0008), and which accounts they switch on."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, repr=False)  # no repr: it would print the keys
class ConnectorKeys:
    github: str | None = None
    brave: str | None = None
    google_maps: str | None = None
    vercel: str | None = None
    vercel_team: str | None = None  # only for a token limited to one team
    supabase: str | None = None
    render: str | None = None
    notion: str | None = None
    discord: str | None = None
    garmin: str | None = None
    steam: str | None = None
    steam_id: str | None = None
    home_assistant: str | None = None
    home_assistant_url: str | None = None
    plaid_client_id: str | None = None  # Plaid's keys only let him sign in; that sign-in is what connects a bank
    plaid_secret: str | None = None
    plaid_url: str | None = None

    def connected(self) -> frozenset[str]:
        """thea.integrations names whose key is set. Nothing writes these rows, so .env is the truth."""
        found = {
            "github": self.github,
            "brave_search": self.brave,
            "google_maps": self.google_maps,
            "vercel": self.vercel,
            "supabase": self.supabase,
            "render": self.render,
            "notion": self.notion,
            "discord": self.discord,
            "garmin": self.garmin,
            "steam": self.steam and self.steam_id,
            "home_assistant": self.home_assistant and self.home_assistant_url,
        }
        return frozenset(name for name, key in found.items() if key)
