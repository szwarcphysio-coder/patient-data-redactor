use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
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

fn find_python_with(modules: &[&str]) -> Option<String> {
    let candidates = [
        "/opt/homebrew/bin/python3",
        "/opt/homebrew/bin/python3.14",
        "/opt/homebrew/bin/python3.13",
        "/opt/homebrew/bin/python3.12",
        "/usr/local/bin/python3",
        "/usr/bin/python3",
    ];
    let check = modules
        .iter()
        .map(|m| format!("import {}", m))
        .collect::<Vec<_>>()
        .join("; ");
    for c in candidates {
        let ok = Command::new(c)
            .args(["-c", &check])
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

fn find_python() -> Option<String> {
    find_python_with(&["fitz"])
}

#[tauri::command]
async fn redact_dicoms(app: AppHandle, folder: String) -> Result<(), String> {
    let script_path = app
        .path()
        .resolve(
            "resources/redact_dicom.py",
            tauri::path::BaseDirectory::Resource,
        )
        .map_err(|e| format!("Nie znaleziono skryptu: {e}"))?;

    let python = find_python_with(&["pydicom"]).ok_or_else(|| {
        "Nie znaleziono python3 z modułem pydicom. Zainstaluj: /opt/homebrew/bin/pip3 install pydicom"
            .to_string()
    })?;

    let extra_path = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin";
    let path_env = std::env::var("PATH").unwrap_or_default();
    let merged_path = format!("{extra_path}:{path_env}");

    let payload = serde_json::json!({ "folder": folder }).to_string();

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

const IMAGE_EXTS: &[&str] = &["jpg", "jpeg", "png", "heic", "heif"];

#[tauri::command]
fn list_images(folder: String) -> Result<Vec<String>, String> {
    let dir = PathBuf::from(&folder);
    if !dir.is_dir() {
        return Err(format!("Nie ma takiego folderu: {folder}"));
    }
    let mut out = Vec::new();
    let entries = fs::read_dir(&dir).map_err(|e| format!("read_dir: {e}"))?;
    for entry in entries.flatten() {
        let path = entry.path();
        if !path.is_file() {
            continue;
        }
        let ext = path
            .extension()
            .and_then(|s| s.to_str())
            .map(|s| s.to_lowercase());
        let stem = path
            .file_stem()
            .and_then(|s| s.to_str())
            .unwrap_or_default()
            .to_string();
        if stem.ends_with("_redacted") {
            continue;
        }
        if let Some(e) = ext {
            if IMAGE_EXTS.contains(&e.as_str()) {
                if let Some(s) = path.to_str() {
                    out.push(s.to_string());
                }
            }
        }
    }
    out.sort();
    Ok(out)
}

#[tauri::command]
fn save_redacted_image(
    source_path: String,
    target_ext: String,
    bytes: Vec<u8>,
) -> Result<String, String> {
    let src = Path::new(&source_path);
    let parent = src
        .parent()
        .ok_or_else(|| "brak folderu nadrzędnego".to_string())?;
    let stem = src
        .file_stem()
        .and_then(|s| s.to_str())
        .ok_or_else(|| "brak nazwy pliku".to_string())?;
    let ext = if target_ext.is_empty() {
        "png".to_string()
    } else {
        target_ext.trim_start_matches('.').to_lowercase()
    };
    let redacted_dir = parent.join("redacted");
    fs::create_dir_all(&redacted_dir).map_err(|e| format!("mkdir: {e}"))?;
    let dst = redacted_dir.join(format!("{stem}_redacted.{ext}"));
    fs::write(&dst, &bytes).map_err(|e| format!("write: {e}"))?;
    dst.to_str()
        .map(|s| s.to_string())
        .ok_or_else(|| "ścieżka non-utf8".to_string())
}

#[tauri::command]
fn read_image_bytes(path: String) -> Result<Vec<u8>, String> {
    fs::read(&path).map_err(|e| format!("read: {e}"))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            redact_folder,
            redact_dicoms,
            list_images,
            save_redacted_image,
            read_image_bytes
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
