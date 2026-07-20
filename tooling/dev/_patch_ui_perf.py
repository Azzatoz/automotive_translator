from pathlib import Path

# --- lib.rs ---
lib = Path(r"d:/tools Linux/tauri-gui/src-tauri/src/lib.rs")
t = lib.read_text(encoding="utf-8")

if "run_python_json_async" not in t:
    t = t.replace(
        """fn run_python_json(args: &[&str]) -> Result<serde_json::Value, String> {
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
}""",
        """fn run_python_json(args: &[&str]) -> Result<serde_json::Value, String> {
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
}""",
    )

t = t.replace(
    """#[tauri::command]
fn scan_project(root: String) -> Result<serde_json::Value, String> {
    run_python_json(&["scan", "--root", &root])
}

#[tauri::command]
fn project_summary(root: String) -> Result<serde_json::Value, String> {
    run_python_json(&["summary", "--root", &root])
}

#[tauri::command]
fn root_presets() -> Result<serde_json::Value, String> {
    run_python_json(&["presets"])
}

#[tauri::command]
fn toolchain_status() -> Result<serde_json::Value, String> {
    run_python_json(&["toolchain-status"])
}

#[tauri::command]
fn run_bridge(args: Vec<String>) -> Result<serde_json::Value, String> {
    let refs: Vec<&str> = args.iter().map(String::as_str).collect();
    run_python_json(&refs)
}""",
    """#[tauri::command]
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
}""",
)

t = t.replace(
    "    let status = child.wait().map_err(|e| e.to_string())?;",
    """    let status = tauri::async_runtime::spawn_blocking(move || child.wait())
        .await
        .map_err(|e| format!("wait task: {e}"))?
        .map_err(|e| e.to_string())?;""",
)
lib.write_text(t, encoding="utf-8")
print("lib.rs ok")
