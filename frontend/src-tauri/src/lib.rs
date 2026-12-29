use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::time::Duration;

fn exchange(host: Ipv4Addr, request: String) -> std::io::Result<String> {
    let timeout = Duration::from_secs(5);
    let addr = SocketAddr::from((host, 47831));
    let mut stream = TcpStream::connect_timeout(&addr, timeout)?;
    stream.set_read_timeout(Some(timeout))?;
    stream.set_write_timeout(Some(timeout))?;
    stream.write_all(request.as_bytes())?;
    let mut response = String::new();
    stream.take(524289).read_to_string(&mut response)?;
    Ok(response)
}

#[tauri::command]
async fn fetch_forecast(host: String, request: String) -> Result<String, String> {
    let ip = host.parse::<Ipv4Addr>().map_err(|_| "Invalid address")?;
    if !(ip.is_private() || ip == Ipv4Addr::LOCALHOST)
        || !(100..=16484).contains(&request.len()) || !request.bytes().all(|c| c.is_ascii_hexdigit()) {
        return Err("Invalid forecast request".into());
    }
    tauri::async_runtime::spawn_blocking(move || exchange(ip, request))
        .await.ok().and_then(Result::ok)
        .filter(|s| !s.is_empty() && s.len() <= 524288)
        .ok_or_else(|| "Check your desktop, network and pairing code.".into())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![fetch_forecast])
        .run(tauri::generate_context!())
        .expect("Unable to start Ledgerly Companion");
}
