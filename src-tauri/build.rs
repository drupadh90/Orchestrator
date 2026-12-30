fn main() {
    let app = tauri_build::AppManifest::new().commands(&[
        "rpc",
        "window_idle",
        "latest_version",
        "open_link",
        "store_key",
        "has_key",
        "remove_key",
    ]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(app))
        .expect("Failed to build the desktop command ACL");
}
