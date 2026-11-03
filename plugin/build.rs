
fn main() {
    let dir = std::env::var("CARGO_MANIFEST_DIR").unwrap();
    println!("cargo:rustc-link-arg=-T{dir}/link/switch32.ld");
    println!("cargo:rustc-link-arg=--build-id=sha1");
    println!("cargo:rustc-link-search=native={dir}/lib");
    println!("cargo:rustc-link-lib=static=mhfx");
    println!("cargo:rerun-if-changed=lib/libmhfx.a");
    println!("cargo:rerun-if-changed=link/switch32.ld");
}

