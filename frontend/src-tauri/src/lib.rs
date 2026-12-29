use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::time::Duration;
use base64::{engine::general_purpose::STANDARD, Engine};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_fs::{FsExt, OpenOptions};

#[tauri::command]
async fn pick_statements(app: tauri::AppHandle) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let paths = app.dialog().file().blocking_pick_files().unwrap_or_default();
        let mut files = Vec::new();
        let mut remaining = 8 * 1024 * 1024;
        for path in paths {
            let mut opts = OpenOptions::new();
            opts.read(true);
            let file = app.fs().open(path, opts).map_err(|_| "Cannot open file")?;
            let mut bytes = Vec::new();
            file.take(remaining + 1).read_to_end(&mut bytes).map_err(|_| "Cannot read file")?;
            if bytes.len() as u64 > remaining { return Err("Select up to 8 MiB at a time.".to_string()); }
            remaining -= bytes.len() as u64;
            files.push(STANDARD.encode(bytes));
        }
        Ok(files.join("\n"))
    }).await.map_err(|_| "File picker failed")?
}

#[tauri::command]
async fn save_report(app: tauri::AppHandle, report: String) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let Some(path) = app.dialog().file().set_file_name("Ledgerly-report.json")
            .blocking_save_file() else { return Ok(String::new()) };
        let mut opts = OpenOptions::new();
        opts.create(true).write(true).truncate(true);
        let mut file = app.fs().open(path, opts).map_err(|_| "Cannot open destination")?;
        file.write_all(report.as_bytes()).map_err(|_| "Cannot write report")?;
        Ok("Saved".to_string())
    }).await.map_err(|_| "File save failed")?
}

fn exchange(host: Ipv4Addr, request: String) -> std::io::Result<String> {
    let timeout = Duration::from_secs(5);
    let addr = SocketAddr::from((host, 47831));
    let mut stream = TcpStream::connect_timeout(&addr, timeout)?;
    let full = request.as_bytes().get(96..100) == Some(b"ffff");
    stream.set_read_timeout(Some(if full { Duration::from_secs(310) } else { timeout }))?;
    stream.set_write_timeout(Some(Duration::from_secs(30)))?;
    stream.write_all(request.as_bytes())?;
    let mut response = String::new();
    stream.take(33554433).read_to_string(&mut response)?;
    Ok(response)
}

#[tauri::command]
async fn fetch_forecast(host: String, request: String) -> Result<String, String> {
    let ip = host.parse::<Ipv4Addr>().map_err(|_| "Invalid address")?;
    if !(ip.is_private() || ip == Ipv4Addr::LOCALHOST)
        || !(100..=16777324).contains(&request.len())
        || !request.as_bytes()[..100].iter().all(|c| c.is_ascii_hexdigit())
        || !request.as_bytes()[100..].iter().all(|c| c.is_ascii_alphanumeric() || b"+/=".contains(c)) {
        return Err("Invalid forecast request".into());
    }
    tauri::async_runtime::spawn_blocking(move || exchange(ip, request))
        .await.ok().and_then(Result::ok)
        .filter(|s| !s.is_empty() && s.len() <= 33554432)
        .ok_or_else(|| "Check your desktop, network and pairing code.".into())
}

#[cfg(target_os = "android")]
struct DevicePlugin(tauri::plugin::PluginHandle<tauri::Wry>);

#[tauri::command]
async fn device_action(app: tauri::AppHandle, action: String) -> Result<String, String> {
    #[cfg(target_os = "android")]
    {
        use tauri::Manager;
        if !matches!(action.as_str(), "unlock" | "scan") {
            return Err("Unsupported action".into());
        }
        let response: std::collections::HashMap<String, String> = app.state::<DevicePlugin>().0
            .run_mobile_plugin(&action, std::collections::HashMap::<String, String>::new())
            .map_err(|_| "Authentication or scan cancelled".to_string())?;
        response.get("value").cloned().ok_or_else(|| "No result".to_string())
    }
    #[cfg(not(target_os = "android"))]
    {
        let _ = (app, action);
        Err("Only available on Android".into())
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let builder = tauri::Builder::default();
    #[cfg(target_os = "android")]
    let builder = builder.plugin(tauri::plugin::Builder::<tauri::Wry>::new("ledger-device")
        .setup(|app, api| {
            use tauri::Manager;
            app.manage(DevicePlugin(api.register_android_plugin("app.ledgerly.companion", "LedgerDevice")?));
            Ok(())
        }).build());
    builder
        .plugin(tauri_plugin_fs::init())
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![fetch_forecast, pick_statements, save_report, device_action])
        .run(tauri::generate_context!())
        .expect("Unable to start Ledgerly Companion");
}
