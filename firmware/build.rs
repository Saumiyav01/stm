use std::env;

fn main() {
    let n = ["B0", "B1R", "B1C", "B2C"]
        .iter()
        .filter(|f| env::var(format!("CARGO_FEATURE_{f}")).is_ok())
        .count();
    if n != 1 {
        panic!("exactly one config feature of B0|B1r|B1c|B2c required, got {n}");
    }
    println!("cargo:rerun-if-changed=build.rs");
}
