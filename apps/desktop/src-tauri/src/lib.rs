use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Manager, RunEvent, WindowEvent,
};

struct TrayBehavior {
    minimize_to_tray: AtomicBool,
    close_to_tray: AtomicBool,
    exiting: AtomicBool,
}

const BACKEND_HOST: &str = "127.0.0.1";
const BACKEND_PORT: u16 = 8741;

struct BackendProcess {
    child: Mutex<Option<Child>>,
    owned: AtomicBool,
    shutting_down: AtomicBool,
}

fn looks_like_root(path: &Path) -> bool {
    path.join("backend").join("asnam").is_dir() && path.join(".venv").exists()
}

fn looks_like_runtime(path: &Path) -> bool {
    path.join("runtime").join("backend").join("asnam").is_dir()
        && (path.join("runtime").join("venv").join("Scripts").join("python.exe").exists()
            || path.join("runtime").join("python").join("python.exe").exists())
}

fn read_install_config(dir: &Path) -> Option<PathBuf> {
    let marker = dir.join("asnam-install.json");
    let text = fs::read_to_string(marker).ok()?;
    let trimmed = text.trim_start_matches('\u{feff}');
    let value: serde_json::Value = serde_json::from_str(trimmed).ok()?;
    if let Some(runtime) = value.get("runtime_root").and_then(|item| item.as_str()) {
        let candidate = PathBuf::from(runtime);
        if looks_like_runtime(&candidate) || looks_like_root(&candidate) {
            return Some(candidate);
        }
    }
    if let Some(source) = value.get("source_root").and_then(|item| item.as_str()) {
        let candidate = PathBuf::from(source);
        if looks_like_root(&candidate) {
            return Some(candidate);
        }
    }
    None
}

fn read_root_marker(dir: &Path) -> Option<PathBuf> {
    let marker = dir.join("asnam-root.txt");
    let text = fs::read_to_string(marker).ok()?;
    let candidate = PathBuf::from(text.trim());
    if looks_like_runtime(&candidate) || looks_like_root(&candidate) {
        Some(candidate)
    } else {
        None
    }
}

fn walk_for_root(start: &Path) -> Option<PathBuf> {
    let mut cursor = start.to_path_buf();
    for _ in 0..8 {
        if looks_like_runtime(&cursor) || looks_like_root(&cursor) {
            return Some(cursor);
        }
        if let Some(found) = read_install_config(&cursor) {
            return Some(found);
        }
        if let Some(found) = read_root_marker(&cursor) {
            return Some(found);
        }
        if !cursor.pop() {
            break;
        }
    }
    None
}

fn project_root() -> Result<PathBuf, String> {
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            if looks_like_runtime(dir) {
                return Ok(dir.to_path_buf());
            }
            if let Some(found) = walk_for_root(dir) {
                return Ok(found);
            }
        }
    }
    if let Ok(explicit) = std::env::var("ASNAM_ROOT") {
        let candidate = PathBuf::from(explicit);
        if looks_like_runtime(&candidate) || looks_like_root(&candidate) {
            return Ok(candidate);
        }
    }
    let manifest = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let dev_root = manifest.join("../../..");
    if let Ok(canonical) = dev_root.canonicalize() {
        if looks_like_root(&canonical) {
            return Ok(canonical);
        }
    }
    Err("Could not find the ASNAM AI Studio project folder. Place asnam-root.txt next to the executable with the project path.".into())
}

fn python_executable(root: &Path) -> PathBuf {
    let runtime_venv = root.join("runtime").join("venv").join("Scripts").join("python.exe");
    if runtime_venv.exists() {
        return runtime_venv;
    }
    if let Ok(explicit) = std::env::var("ASNAM_PYTHON") {
        return PathBuf::from(explicit);
    }
    if runtime_venv.exists() {
        return runtime_venv;
    }
    let windows = root.join(".venv").join("Scripts").join("python.exe");
    if windows.exists() {
        return windows;
    }
    root.join(".venv").join("bin").join("python")
}

fn backend_directory(root: &Path) -> PathBuf {
    let runtime_backend = root.join("runtime").join("backend");
    if runtime_backend.join("asnam").is_dir() {
        return runtime_backend;
    }
    root.join("backend")
}

fn data_directory(root: &Path) -> PathBuf {
    if let Ok(explicit) = std::env::var("ASNAM_DATA_DIR") {
        return PathBuf::from(explicit);
    }
    if looks_like_runtime(root) {
        return root.to_path_buf();
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            if dir.join("asnam-install.json").exists() || looks_like_runtime(dir) {
                return dir.to_path_buf();
            }
        }
    }
    std::env::var_os("LOCALAPPDATA").map(PathBuf::from).unwrap_or_else(|| root.join("data")).join("ASNAM-AI-Studio")
}

fn backend_healthy() -> bool {
    let address = format!("{BACKEND_HOST}:{BACKEND_PORT}");
    let Ok(mut stream) = TcpStream::connect_timeout(
        &address.parse().expect("valid backend socket address"),
        Duration::from_millis(1500),
    ) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(2500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(1500)));
    let request = format!(
        "GET /api/health HTTP/1.1\r\nHost: {BACKEND_HOST}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut buffer = Vec::new();
    let mut chunk = [0_u8; 1024];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                buffer.extend_from_slice(&chunk[..n]);
                let text = String::from_utf8_lossy(&buffer);
                if text.contains("200") && text.contains("ok") && text.contains("ASNAM AI Studio") {
                    return true;
                }
                if buffer.len() > 16_384 {
                    break;
                }
            }
            Err(_) => break,
        }
    }
    let text = String::from_utf8_lossy(&buffer);
    text.contains("200") && text.contains("ok") && text.contains("ASNAM AI Studio")
}

fn backend_port_open() -> bool {
    let address = format!("{BACKEND_HOST}:{BACKEND_PORT}");
    TcpStream::connect_timeout(
        &address.parse().expect("valid backend socket address"),
        Duration::from_millis(1500),
    )
    .is_ok()
}

fn wait_for_backend(timeout: Duration) -> bool {
    let start = Instant::now();
    while start.elapsed() < timeout {
        if backend_healthy() {
            return true;
        }
        thread::sleep(Duration::from_millis(250));
    }
    false
}

fn diagnostics_dir(root: &Path) -> PathBuf {
    let data = data_directory(root).join("logs");
    let _ = fs::create_dir_all(&data);
    data
}

fn write_diagnostic(root: &Path, message: &str) {
    let path = diagnostics_dir(root).join("desktop-startup.log");
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(file, "{message}");
    }
}

fn show_error(message: &str) {
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        let wide: Vec<u16> = std::ffi::OsStr::new(message)
            .encode_wide()
            .chain(std::iter::once(0))
            .collect();
        let title: Vec<u16> = std::ffi::OsStr::new("ASNAM AI Studio")
            .encode_wide()
            .chain(std::iter::once(0))
            .collect();
        unsafe {
            MessageBoxW(std::ptr::null_mut(), wide.as_ptr(), title.as_ptr(), 0x10);
        }
    }
    #[cfg(not(windows))]
    {
        eprintln!("{message}");
    }
}

#[cfg(windows)]
#[link(name = "user32")]
unsafe extern "system" {
    fn MessageBoxW(
        hwnd: *mut core::ffi::c_void,
        text: *const u16,
        caption: *const u16,
        flags: u32,
    ) -> i32;
}

fn spawn_backend(root: &Path) -> Result<Child, String> {
    let python = python_executable(root);
    if !python.exists() {
        return Err(format!(
            "Python interpreter not found at {}. Create the project virtual environment first.",
            python.display()
        ));
    }
    let backend_dir = backend_directory(root);
    if !backend_dir.exists() {
        return Err(format!("Backend directory missing: {}", backend_dir.display()));
    }
    let data_dir = data_directory(root);
    let playwright = data_dir.join("engines").join("ms-playwright");

    let log_dir = diagnostics_dir(root);
    fs::create_dir_all(&log_dir).map_err(|err| err.to_string())?;
    let stdout = fs::File::create(log_dir.join("backend-stdout.log")).map_err(|err| err.to_string())?;
    let stderr = fs::File::create(log_dir.join("backend-stderr.log")).map_err(|err| err.to_string())?;

    let mut command = Command::new(&python);
    command
        .arg("-m")
        .arg("asnam")
        .current_dir(&backend_dir)
        .env("PYTHONPATH", &backend_dir)
        .env("ASNAM_HOST", BACKEND_HOST)
        .env("ASNAM_PORT", BACKEND_PORT.to_string())
        .env("ASNAM_ROOT", root)
        .env("ASNAM_DATA_DIR", &data_dir)
        .env("PLAYWRIGHT_BROWSERS_PATH", playwright)
        .stdin(Stdio::null())
        .stdout(Stdio::from(stdout))
        .stderr(Stdio::from(stderr));

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    command
        .spawn()
        .map_err(|err| format!("Failed to start backend: {err}"))
}

fn request_graceful_shutdown() {
    let address = format!("{BACKEND_HOST}:{BACKEND_PORT}");
    if let Ok(mut stream) = TcpStream::connect_timeout(
        &address.parse().expect("valid backend socket address"),
        Duration::from_millis(400),
    ) {
        let _ = stream.set_write_timeout(Some(Duration::from_millis(800)));
        let request = format!(
            "POST /api/shutdown HTTP/1.1\r\nHost: {BACKEND_HOST}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        );
        let _ = stream.write_all(request.as_bytes());
        thread::sleep(Duration::from_millis(800));
    }
}

fn stop_backend(child: &mut Child) {
    request_graceful_shutdown();
    let start = Instant::now();
    while start.elapsed() < Duration::from_secs(8) {
        match child.try_wait() {
            Ok(Some(_)) => return,
            Ok(None) => thread::sleep(Duration::from_millis(200)),
            Err(_) => break,
        }
    }
    let _ = child.kill();
    let _ = child.wait();
}

fn start_monitor(root: PathBuf, state: Arc<BackendProcess>) {
    thread::spawn(move || {
        let mut failures = 0_u8;
        loop {
            thread::sleep(Duration::from_secs(5));
            if state.shutting_down.load(Ordering::SeqCst) || !state.owned.load(Ordering::SeqCst) {
                failures = 0;
                continue;
            }
            if backend_healthy() {
                failures = 0;
                continue;
            }
            if backend_port_open() {
                write_diagnostic(
                    &root,
                    "Backend port is open but health is slow; leaving the running process in place.",
                );
                failures = 0;
                continue;
            }
            failures = failures.saturating_add(1);
            write_diagnostic(
                &root,
                &format!("Backend health check failed ({failures}/3). Port open=false"),
            );
            if failures < 3 {
                continue;
            }
            if let Ok(mut guard) = state.child.lock() {
                if let Some(child) = guard.as_mut() {
                    if matches!(child.try_wait(), Ok(None)) {
                        write_diagnostic(
                            &root,
                            "Backend process is still running; leaving it in place instead of restarting.",
                        );
                        failures = 0;
                        continue;
                    }
                }
            }
            write_diagnostic(&root, "Backend stayed unhealthy; attempting restart.");
            failures = 0;
            if let Ok(mut guard) = state.child.lock() {
                if let Some(child) = guard.as_mut() {
                    let _ = child.kill();
                    let _ = child.wait();
                }
                match spawn_backend(&root) {
                    Ok(child) => {
                        *guard = Some(child);
                        if wait_for_backend(Duration::from_secs(30)) {
                            write_diagnostic(&root, "Backend restarted and became healthy.");
                        } else {
                            write_diagnostic(&root, "Backend restart did not become healthy.");
                        }
                    }
                    Err(err) => write_diagnostic(&root, &err),
                }
            }
        }
    });
}

#[tauri::command]
fn backend_url() -> String {
    format!("http://{BACKEND_HOST}:{BACKEND_PORT}")
}

#[tauri::command]
fn set_tray_behavior(
    minimize_to_tray: bool,
    close_to_tray: bool,
    state: tauri::State<Arc<TrayBehavior>>,
) {
    state.minimize_to_tray.store(minimize_to_tray, Ordering::SeqCst);
    state.close_to_tray.store(close_to_tray, Ordering::SeqCst);
}

fn show_main_window(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_log::Builder::default().level(log::LevelFilter::Info).build())
        .manage(Arc::new(BackendProcess {
            child: Mutex::new(None),
            owned: AtomicBool::new(false),
            shutting_down: AtomicBool::new(false),
        }))
        .manage(Arc::new(TrayBehavior {
            minimize_to_tray: AtomicBool::new(true),
            close_to_tray: AtomicBool::new(false),
            exiting: AtomicBool::new(false),
        }))
        .invoke_handler(tauri::generate_handler![backend_url, set_tray_behavior])
        .on_window_event(|window, event| {
            let Some(tray) = window.try_state::<Arc<TrayBehavior>>() else {
                return;
            };
            match event {
                WindowEvent::CloseRequested { api, .. } => {
                    if tray.close_to_tray.load(Ordering::SeqCst) && !tray.exiting.load(Ordering::SeqCst) {
                        api.prevent_close();
                        let _ = window.hide();
                    }
                }
                WindowEvent::Resized(_) => {
                    if tray.minimize_to_tray.load(Ordering::SeqCst) && window.is_minimized().unwrap_or(false) {
                        let _ = window.hide();
                    }
                }
                _ => {}
            }
        })
        .setup(|app| {
            let show = MenuItem::with_id(app, "show", "Show ASNAM AI Studio", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Exit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &quit])?;
            let mut tray = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("ASNAM AI Studio")
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => show_main_window(app),
                    "quit" => {
                        if let Some(state) = app.try_state::<Arc<TrayBehavior>>() {
                            state.exiting.store(true, Ordering::SeqCst);
                        }
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main_window(tray.app_handle());
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;

            let root = match project_root() {
                Ok(path) => path,
                Err(err) => {
                    show_error(&err);
                    return Err(err.into());
                }
            };
            write_diagnostic(&root, &format!("Starting desktop shell. Root={}", root.display()));

            if backend_healthy() {
                log::info!("Reusing backend already listening on {BACKEND_HOST}:{BACKEND_PORT}");
                write_diagnostic(&root, "Reused an already healthy backend.");
                return Ok(());
            }

            log::info!("Starting ASNAM backend from {}", root.display());
            match spawn_backend(&root) {
                Ok(child) => {
                    if let Some(state) = app.try_state::<Arc<BackendProcess>>() {
                        *state.child.lock().expect("backend mutex") = Some(child);
                        state.owned.store(true, Ordering::SeqCst);
                        start_monitor(root.clone(), Arc::clone(&state));
                    }
                }
                Err(err) => {
                    write_diagnostic(&root, &err);
                    show_error(&err);
                    return Err(err.into());
                }
            }

            if wait_for_backend(Duration::from_secs(30)) {
                log::info!("Backend is healthy");
                write_diagnostic(&root, "Backend became healthy on 127.0.0.1:8741.");
                Ok(())
            } else {
                let err = "The local backend did not start. Check backend-stderr.log and desktop-startup.log in the local data directory.";
                write_diagnostic(&root, err);
                show_error(err);
                Err(err.into())
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                if let Some(state) = app.try_state::<Arc<BackendProcess>>() {
                    state.shutting_down.store(true, Ordering::SeqCst);
                    state.owned.store(false, Ordering::SeqCst);
                    if let Ok(mut guard) = state.child.lock() {
                        if let Some(child) = guard.as_mut() {
                            stop_backend(child);
                        }
                        *guard = None;
                    }
                }
            }
        });
}
