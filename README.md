# MHGUmod source snapshot

Private source snapshot for developing and rolling back the MHGU Prowler/Palico mod work.

## Contents

- `plugin/`: Rust source and Cargo/Forge build configuration for the Prowler plugin.
- `tools/`: ARC parser/writer and reproducible patch/assembly scripts.
- `docs/`: notes for the current test package and its file-level validation.

## Build inputs

This repository intentionally excludes game files and generated packages. The ARC builders expect a locally available, legally owned and accessible MHGU 1.4 resource dump at `../MHGU1.4解包`, and the Prowler build script expects the local v2 move-table baseline at `../猎猫野兽稳定版_v2`. These inputs are not distributed here.

The plugin build uses the MHGU Forge toolchain and local `libmhfx.a`; compiled `.nro`/`.so` outputs are excluded.

## Snapshot scope

This is a rollback/source snapshot, not a claim that every behavior is game-tested. See `docs/构建与验证.txt` for the validated file scope and outstanding in-game tests.
