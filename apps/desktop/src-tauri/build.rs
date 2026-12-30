fn main() {
    // Listing the commands makes each one need a permission: only the app's own two pages have them.
    let commands = tauri_build::AppManifest::new().commands(&[
        "pending",
        "decide",
        "load_settings",
        "save_settings",
        "layer_ready",
        "layer_solid",
        "layer_keys",
        "layer_open",
        "layer_hide",
        "layer_tune",
        "layer_hands",
        "layer_point",
        "layer_grab",
        "layer_carry",
        "layer_snap",
        "layer_tap",
        "layer_roll",
        "load_keys",
        "listen_for_keys",
        "save_key",
        "save_wheel",
    ]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(commands)).expect("tauri build script");
}
