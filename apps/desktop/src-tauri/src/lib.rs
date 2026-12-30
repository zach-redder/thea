//! THEA on the desktop (docs/desktop.md): her web UI in a native window, push-to-talk from anywhere,
//! native notifications, and the bridge that lets her use this PC one confirmed action at a time.

mod ask;
mod keys;
mod layer;
mod link;
mod settings;
mod tray;
mod windows;

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _folder| windows::show(app)))
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, shortcut, event| keys::pressed(app, shortcut, event.state()))
                .build(),
        )
        .manage(ask::Desk::default())
        .manage(link::Link::default())
        .manage(layer::Layer::default())
        .manage(keys::Keys::default())
        .invoke_handler(tauri::generate_handler![
            ask::pending,
            ask::decide,
            layer::layer_ready,
            layer::layer_solid,
            layer::layer_keys,
            layer::layer_open,
            layer::layer_hide,
            layer::layer_tune,
            layer::layer_hands,
            layer::layer_point,
            layer::layer_grab,
            layer::layer_carry,
            layer::layer_snap,
            layer::layer_tap,
            layer::layer_roll,
            keys::load_keys,
            keys::listen_for_keys,
            keys::save_key,
            keys::save_wheel,
            windows::load_settings,
            windows::save_settings
        ])
        .setup(|app| {
            let handle = app.handle();
            tray::build(handle)?;
            ask::build(handle)?;
            keys::apply(handle);
            windows::show(handle);
            tauri::async_runtime::spawn(link::run(handle.clone()));
            layer::start(handle);
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running THEA");
}
