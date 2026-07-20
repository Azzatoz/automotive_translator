use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::Mutex;

use serde::Serialize;
use tauri::{AppHandle, Emitter};
use tauri_plugin_dialog::DialogExt;

static COMMAND_RUNNING: AtomicBool = AtomicBool::new(false);
static RUNNING_PID: AtomicU32 = AtomicU32::new(0);
static CANCEL_REQUESTED: AtomicBool = AtomicBool::new(false);

#[derive(Serialize, Clone)]
struct CommandLinePayload {
    label: String,
    stream: String,
    line: String,
}

#[derive(Serialize, Clone)]
struct CommandFinishedPayload {
    label: String,
    code: i32,
    cancelled: bool,
}

fn bridge_root(candidate: &PathBuf) -> Option<PathBuf> {
    if candidate.join("scripts/tauri_bridge.py").is_file() {
        candidate.canonicalize().ok().or_else(|| Some(candidate.clone()))
    } else {
        None
    }
}

fn repo_root() -> Result<PathBuf, String> {
    if let Ok(root) = std::env::var("AUTOMOTIVE_TRANSLATOR_ROOT") {
        let p = PathBuf::from(&root);
        if p.join("scripts/tauri_bridge.py").is_file() {
            return Ok(p);
        }
        return Err(format!(
            "AUTOMOTIVE_TRANSLATOR_ROOT не содержит scripts/tauri_bridge.py: {}",
            p.display()
        ));
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let candidates = [
                dir.join("core"),
                dir.join("..").join("core"),
                dir.join("../lib/apk-translator/core"),
                dir.join("automotive-translator"),
            ];
            for candidate in candidates {
                if let Some(root) = bridge_root(&candidate) {
                    return Ok(root);
                }
            }
        }
    }
    let manifest = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    if let Ok(root) = bridge_root(&manifest.join("../../src")) {
        return Ok(root);
    }
    Err(format!(
        "Не найден scripts/tauri_bridge.py (ожидался {:?})",
        manifest.join("../../src")
    ))
}

fn python_program() -> String {
    std::env::var("PYTHON").unwrap_or_else(|_| {
        if cfg!(target_os = "windows") {
            "python".into()
        } else {
            "python3".into()
        }
    })
}

struct PythonBridge {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<std::process::ChildStdout>,
    next_id: AtomicU32,
}

impl PythonBridge {
    fn spawn(repo: &PathBuf) -> Result<Self, String> {
        let mut child = Command::new(python_program())
            .arg(repo.join("scripts/tauri_bridge.py"))
            .arg("serve")
            .current_dir(repo)
            .env("PYTHONUNBUFFERED", "1")
            .env("PYTHONUTF8", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| format!("python serve: {e}"))?;
        let stdin = child.stdin.take().ok_or("python stdin")?;
        let stdout = child.stdout.take().ok_or("python stdout")?;
        Ok(Self {
            child,
            stdin,
            stdout: BufReader::new(stdout),
            next_id: AtomicU32::new(1),
        })
    }

    fn request(&mut self, args: &[&str]) -> Result<serde_json::Value, String> {
        let id = self.next_id.fetch_add(1, Ordering::SeqCst);
        let req = serde_json::json!({ "id": id, "args": args });
        let line = serde_json::to_string(&req).map_err(|e| e.to_string())?;
        writeln!(self.stdin, "{line}").map_err(|e| format!("python write: {e}"))?;
        self.stdin.flush().map_err(|e| format!("python flush: {e}"))?;

        let mut out = String::new();
        loop {
            out.clear();
            self.stdout
                .read_line(&mut out)
                .map_err(|e| format!("python read: {e}"))?;
            let trimmed = out.trim();
            if trimmed.is_empty() {
                return Err("python bridge closed".into());
            }
            let val: serde_json::Value =
                serde_json::from_str(trimmed).map_err(|e| format!("json: {e} | {trimmed}"))?;
            if val.get("id").and_then(|v| v.as_u64()) == Some(u64::from(id)) {
                if val.get("ok").and_then(|v| v.as_bool()) == Some(false) {
                    let err = val
                        .get("error")
                        .and_then(|v| v.as_str())
                        .unwrap_or("bridge error");
                    return Err(err.to_string());
                }
                return Ok(val);
            }
        }
    }
}

static PYTHON_BRIDGE: Mutex<Option<PythonBridge>> = Mutex::new(None);

fn run_python_json(args: &[&str]) -> Result<serde_json::Value, String> {
    let repo = repo_root()?;
    let mut guard = PYTHON_BRIDGE
        .lock()
        .map_err(|_| "python bridge lock".to_string())?;
    if guard.is_none() {
        *guard = Some(PythonBridge::spawn(&repo)?);
    }
    let bridge = guard.as_mut().ok_or("python bridge missing")?;
    match bridge.request(args) {
        Ok(v) => Ok(v),
        Err(e) => {
            *guard = None;
            Err(e)
        }
    }
}

async fn run_python_json_async(args: Vec<String>) -> Result<serde_json::Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let refs: Vec<&str> = args.iter().map(String::as_str).collect();
        run_python_json(&refs)
    })
    .await
    .map_err(|e| format!("python task: {e}"))?
}

fn terminate_pid(pid: u32) -> Result<(), String> {
    if pid == 0 {
        return Ok(());
    }
    #[cfg(unix)]
    {
        let status = Command::new("kill")
            .arg("-TERM")
            .arg(pid.to_string())
            .status()
            .map_err(|e| format!("kill: {e}"))?;
        if status.success() {
            Ok(())
        } else {
            Err(format!("kill exit {:?}", status.code()))
        }
    }
    #[cfg(windows)]
    {
        let status = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .status()
            .map_err(|e| format!("taskkill: {e}"))?;
        if status.success() {
            Ok(())
        } else {
            Err(format!("taskkill exit {:?}", status.code()))
        }
    }
}

#[tauri::command]
fn get_python_program() -> String {
    python_program()
}

#[tauri::command]
fn get_repo_root() -> Result<String, String> {
    repo_root().map(|p| p.to_string_lossy().to_string())
}

#[tauri::command]
async fn pick_project_dir(app: tauri::AppHandle) -> Result<Option<String>, String> {
    let path = tauri::async_runtime::spawn_blocking(move || {
        app.dialog()
            .file()
            .set_title("Папка проекта (Translated)")
            .blocking_pick_folder()
    })
    .await
    .map_err(|e| e.to_string())?;
    Ok(path
        .and_then(|p| p.into_path().ok())
        .map(|p| p.to_string_lossy().to_string()))
}

#[tauri::command]
async fn pick_apk_file(
    app: tauri::AppHandle,
    start_dir: Option<String>,
) -> Result<Option<String>, String> {
    let path = tauri::async_runtime::spawn_blocking(move || {
        let mut dialog = app.dialog().file().set_title("Выберите APK");
        if let Some(dir) = start_dir {
            dialog = dialog.set_directory(dir);
        }
        dialog
            .add_filter("APK", &["apk"])
            .blocking_pick_file()
    })
    .await
    .map_err(|e| e.to_string())?;
    Ok(path
        .and_then(|p| p.into_path().ok())
        .map(|p| p.to_string_lossy().to_string()))
}

#[tauri::command]
async fn pick_src_folder(
    app: tauri::AppHandle,
    start_dir: Option<String>,
) -> Result<Option<String>, String> {
    let path = tauri::async_runtime::spawn_blocking(move || {
        let mut dialog = app
            .dialog()
            .file()
            .set_title("Папка *_src для сборки");
        if let Some(dir) = start_dir {
            dialog = dialog.set_directory(dir);
        }
        dialog.blocking_pick_folder()
    })
    .await
    .map_err(|e| e.to_string())?;
    Ok(path
        .and_then(|p| p.into_path().ok())
        .map(|p| p.to_string_lossy().to_string()))
}

#[tauri::command]
async fn pick_signing_key(app: tauri::AppHandle, kind: String) -> Result<Option<String>, String> {
    let path = tauri::async_runtime::spawn_blocking(move || {
        let mut dialog = app.dialog().file();
        if kind == "pk8" {
            dialog = dialog.set_title("Файл .pk8").add_filter("PK8", &["pk8"]);
        } else {
            dialog = dialog
                .set_title("Файл .x509.pem")
                .add_filter("X509 PEM", &["pem", "x509.pem"]);
        }
        dialog.blocking_pick_file()
    })
    .await
    .map_err(|e| e.to_string())?;
    Ok(path
        .and_then(|p| p.into_path().ok())
        .map(|p| p.to_string_lossy().to_string()))
}

#[tauri::command]
async fn scan_project(root: String) -> Result<serde_json::Value, String> {
    run_python_json_async(vec!["scan".into(), "--root".into(), root]).await
}

#[tauri::command]
async fn project_summary(root: String) -> Result<serde_json::Value, String> {
    run_python_json_async(vec!["summary".into(), "--root".into(), root]).await
}

#[tauri::command]
async fn root_presets() -> Result<serde_json::Value, String> {
    run_python_json_async(vec!["presets".into()]).await
}

#[tauri::command]
async fn toolchain_status() -> Result<serde_json::Value, String> {
    run_python_json_async(vec!["toolchain-status".into()]).await
}

#[tauri::command]
async fn run_bridge(args: Vec<String>) -> Result<serde_json::Value, String> {
    run_python_json_async(args).await
}

#[tauri::command]
async fn run_process(
    app: AppHandle,
    program: String,
    args: Vec<String>,
    cwd: Option<String>,
    label: String,
) -> Result<i32, String> {
    if COMMAND_RUNNING.swap(true, Ordering::SeqCst) {
        return Err("уже выполняется команда".into());
    }
    CANCEL_REQUESTED.store(false, Ordering::SeqCst);
    RUNNING_PID.store(0, Ordering::SeqCst);

    let repo = repo_root()?;
    let work_dir = cwd
        .map(PathBuf::from)
        .unwrap_or_else(|| repo.clone());

    let mut child = Command::new(&program)
        .args(&args)
        .current_dir(&work_dir)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| {
            COMMAND_RUNNING.store(false, Ordering::SeqCst);
            format!("spawn {program}: {e}")
        })?;

    RUNNING_PID.store(child.id(), Ordering::SeqCst);

    let stdout = child.stdout.take();
    let stderr = child.stderr.take();

    let app_out = app.clone();
    let label_out = label.clone();
    let out_handle = tauri::async_runtime::spawn(async move {
        if let Some(out) = stdout {
            let reader = BufReader::new(out);
            for line in reader.lines().map_while(Result::ok) {
                let _ = app_out.emit(
                    "command-line",
                    CommandLinePayload {
                        label: label_out.clone(),
                        stream: "stdout".into(),
                        line,
                    },
                );
            }
        }
    });

    let app_err = app.clone();
    let label_err = label.clone();
    let err_handle = tauri::async_runtime::spawn(async move {
        if let Some(err) = stderr {
            let reader = BufReader::new(err);
            for line in reader.lines().map_while(Result::ok) {
                let _ = app_err.emit(
                    "command-line",
                    CommandLinePayload {
                        label: label_err.clone(),
                        stream: "stderr".into(),
                        line,
                    },
                );
            }
        }
    });

    let status = tauri::async_runtime::spawn_blocking(move || child.wait())
        .await
        .map_err(|e| format!("wait task: {e}"))?
        .map_err(|e| e.to_string())?;
    let _ = out_handle.await;
    let _ = err_handle.await;

    let cancelled = CANCEL_REQUESTED.load(Ordering::SeqCst);
    let code = if cancelled {
        -1
    } else {
        status.code().unwrap_or(-1)
    };
    RUNNING_PID.store(0, Ordering::SeqCst);
    COMMAND_RUNNING.store(false, Ordering::SeqCst);
    let _ = app.emit(
        "command-finished",
        CommandFinishedPayload {
            label,
            code,
            cancelled,
        },
    );
    Ok(code)
}

#[tauri::command]
fn cancel_process() -> Result<bool, String> {
    let pid = RUNNING_PID.load(Ordering::SeqCst);
    if pid == 0 || !COMMAND_RUNNING.load(Ordering::SeqCst) {
        return Ok(false);
    }
    CANCEL_REQUESTED.store(true, Ordering::SeqCst);
    terminate_pid(pid)?;
    Ok(true)
}

#[tauri::command]
fn command_is_running() -> bool {
    COMMAND_RUNNING.load(Ordering::SeqCst)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![
            get_repo_root,
            get_python_program,
            pick_project_dir,
            pick_apk_file,
            pick_src_folder,
            pick_signing_key,
            scan_project,
            project_summary,
            root_presets,
            toolchain_status,
            run_bridge,
            run_process,
            cancel_process,
            command_is_running,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
