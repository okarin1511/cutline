// Hide the console window on Windows release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::sync::Mutex;

use tauri::{Manager, RunEvent};
use tauri_plugin_shell::{process::CommandChild, ShellExt};

struct Server(Mutex<Option<CommandChild>>);

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .setup(|app| {
            let data = app.path().app_data_dir()?;
            std::fs::create_dir_all(&data)?;
            // shortcut: fixed port 8001; if a dev `cutline serve` already holds it, the sidecar exits and the UI uses that one.
            let (mut rx, child) = app
                .shell()
                .sidecar("cutline-server")?
                .args(["8001".to_string(), std::process::id().to_string()])
                .env("CUTLINE_DATA", data)
                .spawn()?;
            // Drain output so the server never blocks on a full pipe.
            tauri::async_runtime::spawn(async move { while rx.recv().await.is_some() {} });
            app.manage(Server(Mutex::new(Some(child))));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to start Cutline")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                if let Some(child) = app.state::<Server>().0.lock().unwrap().take() {
                    let _ = child.kill();
                }
            }
        });
}
