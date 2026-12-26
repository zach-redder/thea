//! The main window (THEA's web UI, with no rights in this app) and the connection window.

use serde::Serialize;
use tauri::{AppHandle, Manager, State, WebviewUrl, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_opener::OpenerExt;
use url::Url;

use crate::link::Link;
use crate::settings::{self, Settings};

/// Speech has to start without a click (the shortcut isn't one). The first part is wry's own default.
/// Every window gets the same: WebView2 refuses a second set of options in one app.
pub const BROWSER: &str = "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection \
                       --autoplay-policy=no-user-gesture-required";

/// F11, as in a browser. The window follows the page into fullscreen by itself (tauri-runtime-wry).
const FULLSCREEN: &str = "if (window.top === window) window.addEventListener('keydown', (e) => { \
    if (e.key !== 'F11') return; \
    e.preventDefault(); \
    if (e.repeat) return; \
    if (document.fullscreenElement) document.exitFullscreen(); \
    else document.documentElement.requestFullscreen({ navigationUI: 'hide' }); \
}, true);";

pub fn show(app: &AppHandle) {
    match app.get_webview_window("main") {
        Some(window) => {
            let _ = window.unminimize();
            let _ = window.show();
            let _ = window.set_focus();
        }
        None => {
            if main(app).is_err() {
                setup(app);
            }
        }
    }
}

/// The key for the dashboard: there and away again.
pub fn toggle(app: &AppHandle) {
    match app.get_webview_window("main") {
        Some(window) if window.is_focused().unwrap_or(false) => {
            let _ = window.minimize();
        }
        _ => show(app),
    }
}

fn main(app: &AppHandle) -> Result<(), String> {
    let settings = settings::load(app).ok_or("not set up")?;
    let token = settings::token().ok_or("not set up")?;
    let home = Url::parse(&settings.web).map_err(|e| e.to_string())?;
    let origin = home.origin();
    let handle = app.clone();
    let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::External(home))
        .title("THEA")
        .inner_size(1180.0, 820.0)
        .min_inner_size(360.0, 600.0)
        .additional_browser_args(BROWSER)
        .initialization_script(pair(&settings.web, &token))
        .initialization_script(FULLSCREEN)
        .on_navigation(move |url| {
            if url.origin() == origin || url.scheme() == "about" {
                return true;
            }
            if matches!(url.scheme(), "http" | "https") {
                let _ = handle.opener().open_url(url.as_str(), None::<&str>); // sign-ins and links: the real browser
            }
            false
        })
        .build()
        .map_err(|e| e.to_string())?;
    let hidden = window.clone();
    window.on_window_event(move |event| {
        if let WindowEvent::CloseRequested { api, .. } = event {
            api.prevent_close(); // she stays in the tray; Quit there ends everything
            let _ = hidden.hide();
        }
    });
    Ok(())
}

/// Pairs the page with the token already given here. Only on her own address, and only if it isn't yet.
pub fn pair(web: &str, token: &str) -> String {
    let (web, token) = (serde_json::json!(web), serde_json::json!(token));
    format!(
        "window.__THEA_DESKTOP__ = true; \
         if (window.top === window && location.origin === {web} && localStorage.getItem('thea.api_token') !== {token}) \
         localStorage.setItem('thea.api_token', {token});"
    )
}

pub fn setup(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("setup") {
        let _ = window.set_focus();
        return;
    }
    let _ = WebviewWindowBuilder::new(app, "setup", WebviewUrl::App("setup.html".into()))
        .title("Connect to THEA")
        .inner_size(480.0, 560.0)
        .resizable(false)
        .additional_browser_args(BROWSER)
        .build();
}

/// Push-to-talk from anywhere: tells the page the key went down or came up.
pub fn talk(app: &AppHandle, down: bool) {
    if crate::layer::talk(app, down) {
        return; // she's on the screen already
    }
    let Some(window) = app.get_webview_window("main") else {
        if down {
            show(app);
        }
        return;
    };
    if down && !window.is_visible().unwrap_or(true) {
        let _ = window.show();
    }
    let _ = window.eval(format!("window.dispatchEvent(new CustomEvent('thea:talk', {{ detail: {down} }}))"));
}

#[derive(Serialize)]
pub struct Shown {
    web: String,
    api: String,
    paired: bool, // there is a token; the token itself is never shown again
}

#[tauri::command]
pub fn load_settings(app: AppHandle) -> Shown {
    let saved = settings::load(&app);
    Shown {
        web: saved.as_ref().map(|s| s.web.clone()).unwrap_or_default(),
        api: saved.map(|s| s.api).unwrap_or_default(),
        paired: settings::token().is_some(),
    }
}

/// `async`: windows can't be opened from a command that runs on the main thread.
#[tauri::command]
pub async fn save_settings(
    app: AppHandle,
    link: State<'_, Link>,
    web: String,
    api: String,
    token: String,
) -> Result<(), String> {
    let new = Settings::new(&web, &api, true, true)?;
    let new = match settings::load(&app) {
        Some(old) => Settings { web: new.web, api: new.api, ..old },
        None => new,
    };
    let token = token.trim();
    if !token.is_empty() {
        settings::save_token(token)?;
    } else if settings::token().is_none() {
        return Err("The token is missing.".into());
    }
    settings::save(&app, &new)?;
    link.changed.notify_one();
    if let Some(old) = app.get_webview_window("main") {
        old.destroy().map_err(|e| e.to_string())?;
    }
    main(&app)?;
    crate::layer::again(&app);
    if let Some(window) = app.get_webview_window("setup") {
        let _ = window.close();
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_strange_token_cannot_break_out_of_the_script() {
        let script = pair("https://thea.test", "a\"); alert(1); (\"");
        assert!(script.contains(r#"a\"); alert(1); (\""#));
    }
}
