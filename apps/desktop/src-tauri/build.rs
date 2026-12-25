fn main() {
    // Listing the commands makes each one need a permission: only the app's own two pages have them.
    let commands = tauri_build::AppManifest::new().commands(&["pending", "decide", "load_settings", "save_settings"]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(commands)).expect("tauri build script");
}
