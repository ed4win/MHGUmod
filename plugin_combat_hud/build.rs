fn main() {
    let dir = std::env::var("CARGO_MANIFEST_DIR").unwrap();
    println!("cargo:rustc-link-arg=-T{dir}/link/switch32.ld");
    println!("cargo:rustc-link-arg=--build-id=sha1");
    println!("cargo:rerun-if-changed=link/switch32.ld");
    println!("cargo:rerun-if-changed=src/lib.rs");
    println!("cargo:rerun-if-changed=src/data.rs");
    println!("cargo:rerun-if-changed=src/lifesteal.rs");
    println!("cargo:rerun-if-changed=src/plugin_config.rs");
    println!("cargo:rerun-if-changed=src/config_storage.rs");
    println!("cargo:rerun-if-changed=conf/attack_damage_display.ini");
}
