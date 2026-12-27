#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
mod bridge;
mod supervisor;
mod updates;
mod vault;

use bridge::Bridge;
use serde_json::Value;
use std::time::Instant;
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager, WebviewWindowBuilder,
};

#[tauri::command]
async fn rpc(
    state: tauri::State<'_, Bridge>,
    method: String,
    params: Value,
) -> Result<Value, String> {
    if !matches!(
        method.as_str(),
        "bootstrap"
            | "settings.save"
            | "settings.location"
            | "config.import"
            | "config.export"
            | "agent.save"
            | "agent.test"
            | "agent.plan"
            | "agent.install"
            | "run.log"
            | "run.stop"
            | "project.add"
            | "chat"
            | "history"
            | "reports.summary"
            | "report.diff"
            | "report.action"
    ) || !params.is_object()
    {
        return Err("Invalid request".into());
    }
    let bridge = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || bridge.call(method, params))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
fn open_link(url: String) -> Result<(), String> {
    if !url.starts_with("https://") || url.contains(['"', '\n', '\r', ' ']) {
        return Err("Invalid HTTPS link".into());
    }
    std::process::Command::new("explorer.exe")
        .env_remove("ORCHESTRATOR_MCP_TOKEN")
        .arg(url)
        .spawn()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

fn show(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    } else if let Ok(builder) = WebviewWindowBuilder::from_config(app, &app.config().app.windows[0])
    {
        let _ = builder.title(app.package_info().name.clone()).build();
    }
}

fn main() {
    // Do this before creating any threads or constructing the application.
    for key in [
        "GIT_DIR",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_WORK_TREE",
        "GIT_OBJECT_DIRECTORY",
    ] {
        std::env::remove_var(key);
    }
    let start = Instant::now();
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| show(app)))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .invoke_handler(tauri::generate_handler![
            rpc,
            open_link,
            updates::check_update,
            updates::install_update,
            vault::store_key,
            vault::has_key,
            vault::remove_key
        ])
        .setup(move |app| {
            app.manage(Bridge::start(app.handle().clone(), start));
            WebviewWindowBuilder::from_config(app, &app.config().app.windows[0])?
                .title(app.package_info().name.clone())
                .build()?;
            let open = MenuItem::with_id(app, "open", "Open", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &quit])?;
            TrayIconBuilder::new()
                .icon(app.default_window_icon().unwrap().clone())
                .tooltip(app.package_info().name.clone())
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, e| match e.id.as_ref() {
                    "open" => show(app),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, e| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = e
                    {
                        show(tray.app_handle())
                    }
                })
                .build(app)?;
            Ok(())
        })
        .on_window_event(|win, e| match e {
            tauri::WindowEvent::Resized(_) if win.is_minimized().unwrap_or(false) => {
                if let Some(window) = win.app_handle().get_webview_window("main") {
                    let _ = window.destroy();
                }
            }
            tauri::WindowEvent::CloseRequested { .. } => win.app_handle().exit(0),
            _ => {}
        })
        .build(tauri::generate_context!())
        .expect("Desktop initialization failed")
        .run(|app, event| match event {
            tauri::RunEvent::ExitRequested {
                code: None, api, ..
            } => api.prevent_exit(),
            tauri::RunEvent::Exit => {
                supervisor::shutdown();
                app.state::<Bridge>().shutdown()
            }
            _ => {}
        });
}
