//! Where THEA lives, and the key to her. Addresses go in a small file; the token goes in Windows'
//! Credential Manager and never into a file.

use std::collections::BTreeMap;
use std::path::PathBuf;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager};
use url::Url;

const SERVICE: &str = "dev.thea.desktop";
const ACCOUNT: &str = "api-token";

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Settings {
    pub web: String, // the page the window shows
    pub api: String, // the agent
    #[serde(default = "on")]
    pub access: bool, // whether THEA may ask to use this PC at all
    #[serde(default = "on")]
    pub free: bool, // whether she only asks about what policy::Plan::asks says; off: about everything
    #[serde(default = "on")]
    pub hologram: bool, // the orb and everything that floats around it
    #[serde(default = "on")]
    pub wheel: bool, // whether holding the middle mouse button opens her menu
    #[serde(default)]
    pub keys: BTreeMap<String, String>, // what he changed in keys.rs; the rest is as it started
}

fn on() -> bool {
    true
}

impl Settings {
    /// Plain http only on this computer: anywhere else the token would travel readable.
    pub fn new(web: &str, api: &str, access: bool, free: bool) -> Result<Self, String> {
        Ok(Self {
            web: address(web)?,
            api: address(api)?,
            access,
            free,
            hologram: true,
            wheel: true,
            keys: BTreeMap::new(),
        })
    }

    pub fn socket(&self) -> String {
        format!("ws{}/api/v1/desktop", self.api.trim_start_matches("http"))
    }
}

fn address(text: &str) -> Result<String, String> {
    let url = Url::parse(text.trim()).map_err(|_| format!("\"{}\" isn't an address.", text.trim()))?;
    let here = matches!(url.host_str(), Some("localhost" | "127.0.0.1"));
    if url.scheme() != "https" && !(url.scheme() == "http" && here) {
        return Err("The address has to start with https://".into());
    }
    if !url.username().is_empty() || url.password().is_some() {
        return Err("The address can't have a sign-in in it.".into());
    }
    Ok(url.origin().ascii_serialization())
}

fn file(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(app.path().app_config_dir().map_err(|e| e.to_string())?.join("settings.json"))
}

pub fn load(app: &AppHandle) -> Option<Settings> {
    let raw: Settings = serde_json::from_slice(&std::fs::read(file(app).ok()?).ok()?).ok()?;
    let checked = Settings::new(&raw.web, &raw.api, raw.access, raw.free).ok()?; // checked again: the file can be edited by hand
    Some(Settings { web: checked.web, api: checked.api, ..raw })
}

pub fn save(app: &AppHandle, settings: &Settings) -> Result<(), String> {
    let path = file(app)?;
    if let Some(folder) = path.parent() {
        std::fs::create_dir_all(folder).map_err(|e| e.to_string())?;
    }
    let text = serde_json::to_vec_pretty(settings).map_err(|e| e.to_string())?;
    std::fs::write(path, text).map_err(|e| format!("Couldn't save the settings ({e})."))
}

fn vault() -> Result<keyring::Entry, String> {
    keyring::Entry::new(SERVICE, ACCOUNT).map_err(|e| format!("Couldn't reach Credential Manager ({e})."))
}

pub fn token() -> Option<String> {
    vault().ok()?.get_password().ok()
}

pub fn save_token(token: &str) -> Result<(), String> {
    vault()?.set_password(token).map_err(|e| format!("Couldn't save the token ({e})."))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn addresses_are_https_unless_they_are_this_computer() {
        let ok = Settings::new("https://thea.example.ts.net/", "https://thea.example.ts.net:8443", true, true).unwrap();
        assert_eq!(ok.web, "https://thea.example.ts.net");
        assert_eq!(ok.socket(), "wss://thea.example.ts.net:8443/api/v1/desktop");
        assert_eq!(
            Settings::new("http://localhost:3000", "http://localhost:8000", true, true).unwrap().socket(),
            "ws://localhost:8000/api/v1/desktop"
        );
        for bad in
            ["http://thea.example.com", "https://a:b@example.com", "javascript:1", "", "http://localhost.evil.com"]
        {
            assert!(Settings::new(bad, "https://example.com", true, true).is_err(), "{bad}");
        }
    }
}
