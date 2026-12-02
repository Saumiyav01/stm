use std::env;

fn main() {
    // `-Tlink.ld` comes from firmware/.cargo/config.toml; the script sits next to this file.
    let dir = env::current_dir().unwrap();
    println!("cargo:rustc-link-search={}", dir.display());
    println!("cargo:rerun-if-changed=link.ld");
    println!("cargo:rerun-if-changed=build.rs");
}
