//! The tray icon: she's here, whether she's connected, and the switch that takes her access away.

use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager};

use crate::{link::Link, settings, windows};

const ID: &str = "thea";

/// The switch in the menu, so it can follow when the hologram is hidden from its own button.
pub struct Hologram(pub CheckMenuItem<tauri::Wry>);

pub fn say(app: &AppHandle, text: &str) {
    if let Some(tray) = app.tray_by_id(ID) {
        let _ = tray.set_tooltip(Some(text));
    }
}

pub fn build(app: &AppHandle) -> tauri::Result<()> {
    let allowed = settings::load(app).is_none_or(|s| s.access);
    let open = MenuItem::with_id(app, "open", "Open THEA", true, None::<&str>)?;
    let access = CheckMenuItem::with_id(app, "access", "Let THEA ask to use this PC", true, allowed, None::<&str>)?;
    let free = settings::load(app).is_none_or(|s| s.free);
    let free = CheckMenuItem::with_id(app, "free", "Use this PC without asking each time", true, free, None::<&str>)?;
    let shown = settings::load(app).is_none_or(|s| s.hologram);
    let hologram = CheckMenuItem::with_id(app, "hologram", "Show the hologram", true, shown, None::<&str>)?;
    app.manage(Hologram(hologram.clone()));
    let keys = MenuItem::with_id(app, "keys", "Keys and mouse...", true, None::<&str>)?;
    let connection = MenuItem::with_id(app, "connection", "Connection...", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let line = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(app, &[&open, &hologram, &access, &free, &keys, &connection, &line, &quit])?;
    let mut tray = TrayIconBuilder::with_id(ID).tooltip("THEA").menu(&menu).show_menu_on_left_click(false);
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.on_menu_event(move |app, event| match event.id.as_ref() {
        "open" => windows::show(app),
        "keys" => crate::keys::window(app),
        "connection" => windows::setup(app),
        "quit" => app.exit(0),
        "access" => {
            let wanted = access.is_checked().unwrap_or(false);
            let saved = settings::load(app).map(|s| settings::save(app, &settings::Settings { access: wanted, ..s }));
            if !matches!(saved, Some(Ok(()))) {
                let _ = access.set_checked(!wanted); // never show a switch position that isn't real
            }
            app.state::<Link>().changed.notify_one();
        }
        "hologram" => crate::layer::want(app, hologram.is_checked().unwrap_or(false)),
        "free" => {
            let wanted = free.is_checked().unwrap_or(false);
            let saved = settings::load(app).map(|s| settings::save(app, &settings::Settings { free: wanted, ..s }));
            if !matches!(saved, Some(Ok(()))) {
                let _ = free.set_checked(!wanted);
            }
        }
        _ => {}
    })
    .on_tray_icon_event(|tray, event| {
        let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event else {
            return;
        };
        windows::show(tray.app_handle());
    })
    .build(app)?;
    Ok(())
}
