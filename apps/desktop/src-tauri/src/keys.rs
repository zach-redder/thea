//! The keys that reach THEA from anywhere (docs/desktop.md#keys). Zach chooses them in the app's own window.

use std::collections::BTreeMap;
use std::sync::{Mutex, MutexGuard};

use serde::Serialize;
use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};
use thea_bridge::act;

use crate::settings::{self, Settings};
use crate::{layer, windows};

/// What a key can do: its name for the page, what Zach reads, and the keys it starts with. None of them can answer
/// one of her questions: she can press keys too.
pub const ACTIONS: [(&str, &str, &str); 14] = [
    ("talk", "Talk to her", "Ctrl+Alt+Space"),
    ("stop", "Stop her", "Ctrl+Alt+X"),
    ("mute", "Microphone on or off", "Ctrl+Alt+M"),
    ("type", "Type to her", "Ctrl+Alt+C"),
    ("look", "Look at my screen", "Ctrl+Alt+L"),
    ("what", "What's this, under my pointer?", "Ctrl+Alt+Q"),
    ("day", "Your day", "Ctrl+Alt+D"),
    ("pc", "This computer", "Ctrl+Alt+P"),
    ("workshop", "Open or put away the workshop", "Ctrl+Alt+W"),
    ("clear", "Clear the screen of her panels", "Ctrl+Alt+Backspace"),
    ("sleep", "Send her to sleep or wake her", "Ctrl+Alt+S"),
    ("hands", "Move things with your hands", "Ctrl+Alt+G"),
    ("hologram", "Show or hide the hologram", "Ctrl+Alt+H"),
    ("dashboard", "Open or put away the dashboard", "Ctrl+Alt+T"),
];

type Chosen = BTreeMap<String, String>;

/// The keys that are live, and what they do.
#[derive(Default)]
pub struct Keys(Mutex<Vec<(Shortcut, &'static str)>>);

impl Keys {
    fn live(&self) -> MutexGuard<'_, Vec<(Shortcut, &'static str)>> {
        self.0.lock().unwrap_or_else(|e| e.into_inner())
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Key {
    action: &'static str,
    label: &'static str,
    keys: String, // empty: none
    problem: Option<String>,
}

/// Keys as text. A letter without Ctrl, Alt or Win would be gone from every program.
fn combo(text: &str) -> Result<Shortcut, String> {
    let found: Shortcut = text.parse().map_err(|_| format!("{text} can't be used."))?;
    let held = Modifiers::CONTROL | Modifiers::ALT | Modifiers::SUPER;
    if !found.mods.intersects(held) && !alone(found.key) {
        return Err("Hold Ctrl, Alt or Win with it.".into());
    }
    Ok(found)
}

/// Keys that nothing is typed with.
fn alone(key: Code) -> bool {
    let name = key.to_string();
    let function = name.strip_prefix('F').and_then(|n| n.parse::<u8>().ok()).is_some();
    function || ["Pause", "ScrollLock"].contains(&name.as_str())
}

fn keys_for<'a>(action: &str, first: &'a str, chosen: &'a Chosen) -> &'a str {
    chosen.get(action).map_or(first, String::as_str)
}

/// What's wrong with giving an action these keys, if anything. Empty keys are fine: it has none then.
fn refused(action: &str, keys: &str, chosen: &Chosen) -> Option<String> {
    if keys.is_empty() {
        return None;
    }
    let wanted = match combo(keys) {
        Ok(wanted) => wanted,
        Err(problem) => return Some(problem),
    };
    ACTIONS
        .iter()
        .filter(|(other, ..)| *other != action)
        .find(|(other, _, first)| combo(keys_for(other, first, chosen)).is_ok_and(|c| c == wanted))
        .map(|(_, label, _)| format!("Already used for \u{201c}{label}\u{201d}."))
}

/// Makes the chosen keys live and says how that went. Another program may own one already.
pub fn apply(app: &AppHandle) -> Vec<Key> {
    let chosen = settings::load(app).map(|s| s.keys).unwrap_or_default();
    let mut live = vec![];
    let _ = app.global_shortcut().unregister_all();
    let list = ACTIONS
        .iter()
        .map(|&(action, label, first)| {
            let keys = keys_for(action, first, &chosen).to_owned();
            let problem = if keys.is_empty() {
                None
            } else {
                match combo(&keys) {
                    Ok(found) if app.global_shortcut().register(found).is_ok() => {
                        live.push((found, action));
                        None
                    }
                    Ok(_) => Some("Another program has these keys.".into()),
                    Err(problem) => Some(problem),
                }
            };
            Key { action, label, keys, problem }
        })
        .collect();
    *app.state::<Keys>().live() = live;
    list
}

pub fn pressed(app: &AppHandle, shortcut: &Shortcut, state: ShortcutState) {
    let action = app.state::<Keys>().live().iter().find(|(s, _)| s == shortcut).map(|(_, a)| *a);
    let Some(action) = action else { return };
    let down = state == ShortcutState::Pressed;
    if action == "talk" {
        return windows::talk(app, down);
    }
    // While the keyboard is hers the only thing he can want is for her to stop.
    if down && (action == "stop" || !act::hands_busy()) {
        run(app, action);
    }
}

fn run(app: &AppHandle, action: &str) {
    match action {
        "dashboard" => windows::toggle(app),
        "hologram" => {
            let shown = settings::load(app).is_some_and(|s| s.hologram);
            layer::want(app, !shown);
        }
        _ => layer::order(app, action),
    }
}

pub fn window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("keys") {
        let _ = window.set_focus();
        return;
    }
    let built = WebviewWindowBuilder::new(app, "keys", WebviewUrl::App("keys.html".into()))
        .title("Keys for THEA")
        .inner_size(520.0, 760.0)
        .min_inner_size(420.0, 420.0)
        .additional_browser_args(windows::BROWSER)
        .build();
    if let Ok(window) = built {
        let handle = app.clone();
        window.on_window_event(move |event| {
            if let tauri::WindowEvent::Destroyed | tauri::WindowEvent::Focused(false) = event {
                apply(&handle); // it may have been listening for new keys
            }
        });
    }
}

#[derive(Serialize)]
pub struct All {
    keys: Vec<Key>,
    wheel: bool,
}

#[tauri::command]
pub fn load_keys(app: AppHandle) -> All {
    All { keys: apply(&app), wheel: settings::load(&app).is_none_or(|s| s.wheel) }
}

/// While he presses the new keys, the old ones mustn't go off.
#[tauri::command]
pub fn listen_for_keys(app: AppHandle) {
    let _ = app.global_shortcut().unregister_all();
}

/// `keys`: None goes back to what it started with.
#[tauri::command]
pub fn save_key(app: AppHandle, action: String, keys: Option<String>) -> Result<All, String> {
    let settings = settings::load(&app).ok_or("Connect to THEA first.")?;
    let mut chosen = settings.keys.clone();
    let known = ACTIONS.iter().find(|(a, ..)| *a == action).ok_or("There's no such thing.")?;
    let wanted = keys.as_deref().unwrap_or(known.2);
    if let Some(problem) = refused(&action, wanted, &chosen) {
        apply(&app);
        return Err(problem);
    }
    match keys {
        Some(keys) => chosen.insert(action, keys),
        None => chosen.remove(&action),
    };
    settings::save(&app, &Settings { keys: chosen, ..settings })?;
    Ok(load_keys(app))
}

#[tauri::command]
pub fn save_wheel(app: AppHandle, on: bool) -> Result<(), String> {
    let settings = settings::load(&app).ok_or("Connect to THEA first.")?;
    settings::save(&app, &Settings { wheel: on, ..settings })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_she_starts_with_works_and_nothing_is_there_twice() {
        for (action, _, first) in ACTIONS {
            assert_eq!(refused(action, first, &Chosen::new()), None, "{action}");
        }
    }

    #[test]
    fn a_key_that_is_typed_with_needs_another_held_down() {
        for fine in ["Ctrl+M", "Super+Shift+Digit1", "F8", "Shift+F2", "Pause", "Alt+Backquote"] {
            assert!(combo(fine).is_ok(), "{fine}");
        }
        for bad in ["M", "Shift+M", "Space", "Enter", "Ctrl", "", "Ctrl+Nonsense"] {
            assert!(combo(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn two_things_never_share_keys_however_they_are_written() {
        let mut chosen = Chosen::new();
        assert!(refused("day", "Alt+Ctrl+KeyM", &chosen).unwrap().contains("Microphone"));
        chosen.insert("mute".into(), String::new()); // he took them away there
        assert_eq!(refused("day", "Alt+Ctrl+KeyM", &chosen), None);
        assert_eq!(refused("day", "", &chosen), None);
    }
}
