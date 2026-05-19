use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};
use std::thread;

use serde::Deserialize;
use tauri::{AppHandle, Emitter, Manager};

#[derive(Deserialize)]
struct RedactInput {
    folder: String,
    phrases: Vec<String>,
    preview: bool,
}

#[tauri::command]
async fn redact_folder(app: AppHandle, input: RedactInput) -> Result<(), String> {
    let script_path = app
        .path()
        .resolve(
            "resources/redact_engine.py",
            tauri::path::BaseDirectory::Resource,
        )
        .map_err(|e| format!("Nie znaleziono skryptu: {e}"))?;

    let payload = serde_json::json!({
        "folder": input.folder,
        "phrases": input.phrases,
        "preview": input.preview,
    })
    .to_string();

    let python = find_python().ok_or_else(|| {
        "Nie znaleziono python3 z modułem pymupdf. Zainstaluj: brew install python@3.14 && /opt/homebrew/bin/pip3 install pymupdf"
            .to_string()
    })?;

    let extra_path = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin";
    let path_env = std::env::var("PATH").unwrap_or_default();
    let merged_path = format!("{extra_path}:{path_env}");

    let mut child = Command::new(&python)
        .arg(&script_path)
        .env("PATH", merged_path)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("{} spawn failed: {e}", python))?;

    if let Some(mut stdin) = child.stdin.take() {
        stdin
            .write_all(payload.as_bytes())
            .map_err(|e| format!("write stdin: {e}"))?;
    }

    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "brak stdout".to_string())?;
    let stderr = child
        .stderr
        .take()
        .ok_or_else(|| "brak stderr".to_string())?;

    let app_for_out = app.clone();
    let out_handle = thread::spawn(move || {
        let reader = BufReader::new(stdout);
        for line in reader.lines().flatten() {
            if let Ok(json) = serde_json::from_str::<serde_json::Value>(&line) {
                let _ = app_for_out.emit("redact://event", json);
            }
        }
    });

    let app_for_err = app.clone();
    let err_handle = thread::spawn(move || {
        let reader = BufReader::new(stderr);
        let mut buf = String::new();
        for line in reader.lines().flatten() {
            buf.push_str(&line);
            buf.push('\n');
        }
        if !buf.is_empty() {
            let _ = app_for_err.emit(
                "redact://event",
                serde_json::json!({"type": "stderr", "message": buf}),
            );
        }
    });

    let status = child.wait().map_err(|e| format!("wait failed: {e}"))?;
    let _ = out_handle.join();
    let _ = err_handle.join();

    if !status.success() {
        return Err(format!("python3 exit code {:?}", status.code()));
    }
    Ok(())
}

fn find_python() -> Option<String> {
    let candidates = [
        "/opt/homebrew/bin/python3",
        "/opt/homebrew/bin/python3.14",
        "/opt/homebrew/bin/python3.13",
        "/opt/homebrew/bin/python3.12",
        "/usr/local/bin/python3",
        "/usr/bin/python3",
    ];
    for c in candidates {
        let ok = Command::new(c)
            .args(["-c", "import fitz"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|s| s.success())
            .unwrap_or(false);
        if ok {
            return Some(c.to_string());
        }
    }
    None
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![redact_folder])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
