fn main() {
    // The mobile cdylib has no public entry points on Windows. MinGW otherwise
    // auto-exports every symbol in a debug build and can overflow the PE table.
    if std::env::var("TARGET").is_ok_and(|t| t.ends_with("windows-gnu")) {
        println!("cargo:rustc-cdylib-link-arg=-Wl,--exclude-all-symbols");
    }
    tauri_build::build()
}
