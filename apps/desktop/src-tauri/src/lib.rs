//! THEA on the desktop (docs/desktop.md): her web UI in a native window, push-to-talk from anywhere,
//! native notifications, and the bridge that lets her use this PC one confirmed action at a time.

mod ask;
mod layer;
mod link;
mod settings;
mod tray;
mod windows;

use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

pub fn run() {
    let talk = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::ALT), Code::Space);
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _folder| windows::show(app)))
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(move |app, shortcut, event| {
                    if shortcut == &talk {
                        windows::talk(app, event.state() == ShortcutState::Pressed);
                    }
                })
                .build(),
        )
        .manage(ask::Desk::default())
        .manage(link::Link::default())
        .manage(layer::Layer::default())
        .invoke_handler(tauri::generate_handler![
            ask::pending,
            ask::decide,
            layer::layer_ready,
            layer::layer_solid,
            layer::layer_keys,
            layer::layer_open,
            layer::layer_hide,
            windows::load_settings,
            windows::save_settings
        ])
        .setup(move |app| {
            let handle = app.handle();
            tray::build(handle)?;
            ask::build(handle)?;
            // Another program may already own the shortcut; everything else still works then.
            if let Err(err) = app.global_shortcut().register(talk) {
                eprintln!("push-to-talk shortcut unavailable: {err}");
            }
            windows::show(handle);
            tauri::async_runtime::spawn(link::run(handle.clone()));
            layer::start(handle);
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running THEA");
}
