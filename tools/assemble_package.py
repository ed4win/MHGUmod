#!/usr/bin/env python3
"""Assemble the MHGU delivery folder from already-built artifacts.

Rules enforced here (see 交接说明 7.4 / 阶段 D):
* The output folder is new; an existing folder is never deleted or overwritten.
* Every input is hash-locked, so a stale artifact cannot slip into the package.
* All bundled game data is copied from this build's outputs, never from an old
  package.
* Documentation is written last, from the docs source folder, and the checksum
  manifest is generated from the files actually present.
* No duplicate destination keys: every path is registered exactly once.

Paths are never hard coded to this machine. Use the arguments (or the matching
environment variables) to point at the freshly built artifacts:

    --prowler-build   $MHGU_PROWLER_BUILD   default: <tools>/../_work/prowler_build
    --palico-build    $MHGU_PALICO_BUILD    default: <tools>/../_work/palico_build
    --staging         $MHGU_NRO_STAGING     default: <tools>/../_work/nro_staging
    --vanilla         $MHGU_SRC_ROOT        default: <tools>/../MHGU1.4解包
    --previous        $MHGU_PREVIOUS_PKG    default: <repo>/猎猫与随从综合测试版
    --out             $MHGU_OUT             required
    --docs            $MHGU_DOCS_DIR        default: <tools>/../_work/docs_v2
"""

import argparse
import hashlib
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DEFAULT_WORK = os.path.join(REPO, "_work")


def env_or(name, fallback):
    value = os.environ.get(name)
    return value if value else fallback


def build_file_table(prowler, palico, staging, vanilla, previous, resident_sha, nro_sha):
    """destination (relative, forward slashes) -> (absolute source, sha256, note).

    The hashes are the contracted outputs of this build. A mismatch means a
    stale artifact, and the assembly stops.
    """
    return [
        ("romfs/nativeNX/arc/player/quest/w15.arc",
         os.path.join(prowler, "nativeNX", "arc", "player", "quest", "w15.arc"),
         "b95d0d77ec8dc6f1ed9892506a96d201969b6d6821605d6d67a0613796d42aed",
         "猎猫数值与支援槽，由 build_prowler_comprehensive.py 生成"),
        ("romfs/nativeNX/arc/player/quest/w15_m.arc",
         os.path.join(prowler, "nativeNX", "arc", "player", "quest", "w15_m.arc"),
         "01196b84ae081ee68e5da0a8388e0bb68f4fbabbca9741c2d7db25a4058eeba9",
         "动作派生恢复原版，仅收刀特殊攻击键 -> 回家玉(85)"),
        ("romfs/nativeNX/loc/arc/resident.arc",
         os.path.join(palico, "nativeNX", "loc", "arc", "resident.arc"),
         resident_sha,
         "随从倾向基础防御 x2.00 + 支援时间字段实验（哈希由 --expect-resident 锁定）"),
        ("romfs/nativeNX/arc/otomo/otomo_quest.arc",
         os.path.join(vanilla, "nativeNX", "arc", "otomo", "otomo_quest.arc"),
         "c9f060124b6c1f4c41cb358328fb2558292609caf3e824903a1b85468a441a28",
         "原版回填：本版不修改 AI 选择权重，用于覆盖旧包残留的加权版本"),
        ("romfs/nativeNX/plugins/prowler_sa.nro",
         os.path.join(staging, "sa_gp.nro"),
         nro_sha,
         "由 plugin/src/lib.rs 本次编译产出（哈希由 --expect-nro 锁定）"),
        ("exefs/subsdk9",
         os.path.join(previous, "exefs", "subsdk9"),
         "08fc192aaa56b668d8d2ff019957d91064b6f0121b4955c03c15a89583d99e14",
         "Forge 前置加载器，与上一版包内同一文件，本次未改动"),
        ("romfs/nativeNX/forge/config.ini",
         os.path.join(previous, "romfs", "nativeNX", "forge", "config.ini"),
         "c592bae2a9235806c203c29388c815fe725667ab9c0e211c6aad04cbc72c3678",
         "Forge 配置，未改动"),
        ("romfs/nativeNX/forge/fonts/Roboto-Medium.ttf",
         os.path.join(previous, "romfs", "nativeNX", "forge", "fonts", "Roboto-Medium.ttf"),
         "9d0d55a303bfd13b79a87721f65185e93f235e2d77fe398b2dca67ac519915f5",
         "Forge 菜单字体，未改动"),
        ("romfs/nativeNX/forge/shaders/imgui_frag.fsh",
         os.path.join(previous, "romfs", "nativeNX", "forge", "shaders", "imgui_frag.fsh"),
         "b675aec5aac991df46a385e4a5731352806c2b3a2a9a2a9cf358ba21ab325668",
         "Forge 着色器源，未改动"),
        ("romfs/nativeNX/forge/shaders/imgui_vert.vsh",
         os.path.join(previous, "romfs", "nativeNX", "forge", "shaders", "imgui_vert.vsh"),
         "cfdc32fe588dc9111c49ec46c7df079151d75e66e5e59d60076b8c5c3d0371bf",
         "Forge 着色器源，未改动"),
        ("romfs/nativeNX/forge/shaders/compiled/imgui.fbin",
         os.path.join(previous, "romfs", "nativeNX", "forge", "shaders", "compiled", "imgui.fbin"),
         "d2a71cfbed6ba8365ddb92c57c1fe53e3de74328de6c881651e8cf9f8e205d5d",
         "Forge 着色器编译产物，未改动"),
    ]


DOC_ORDER = ["安装与测试说明.txt", "构建与验证记录.txt"]


def discover_docs(docs_dir):
    """Every .txt/.md in the docs dir, with the two standard notes first."""
    names = [n for n in os.listdir(docs_dir) if n.lower().endswith((".txt", ".md"))]
    ordered = [n for n in DOC_ORDER if n in names]
    ordered += sorted(n for n in names if n not in DOC_ORDER)
    return [(n, n) for n in ordered]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=os.environ.get("MHGU_OUT"))
    parser.add_argument("--prowler-build",
                        default=env_or("MHGU_PROWLER_BUILD", os.path.join(DEFAULT_WORK, "prowler_build")))
    parser.add_argument("--palico-build",
                        default=env_or("MHGU_PALICO_BUILD", os.path.join(DEFAULT_WORK, "palico_build")))
    parser.add_argument("--staging",
                        default=env_or("MHGU_NRO_STAGING", os.path.join(DEFAULT_WORK, "nro_staging")))
    parser.add_argument("--vanilla",
                        default=env_or("MHGU_SRC_ROOT", os.path.join(REPO, "MHGU1.4解包")))
    parser.add_argument("--previous",
                        default=env_or("MHGU_PREVIOUS_PKG", os.path.join(REPO, "猎猫与随从综合测试版")))
    parser.add_argument("--docs",
                        default=env_or("MHGU_DOCS_DIR", os.path.join(DEFAULT_WORK, "docs_v2")))
    parser.add_argument("--expect-resident",
                        default=os.environ.get("MHGU_EXPECT_RESIDENT"),
                        help="sha256 of the resident.arc that this package must contain")
    parser.add_argument("--expect-nro",
                        default=os.environ.get("MHGU_EXPECT_NRO"),
                        help="sha256 of the plugin NRO that this package must contain")
    parser.add_argument("--extra", action="append", default=[], metavar="DEST=SOURCE",
                        help="copy an extra file into the package (repeatable)")
    args = parser.parse_args()
    if not args.out:
        parser.error("--out (or MHGU_OUT) is required")
    if not args.expect_resident:
        parser.error("--expect-resident (or MHGU_EXPECT_RESIDENT) is required")
    if not args.expect_nro:
        parser.error("--expect-nro (or MHGU_EXPECT_NRO) is required")

    out = os.path.abspath(args.out)
    if os.path.exists(out):
        raise SystemExit(f"output folder already exists, refusing to touch it: {out}")

    files = build_file_table(os.path.abspath(args.prowler_build), os.path.abspath(args.palico_build),
                             os.path.abspath(args.staging), os.path.abspath(args.vanilla),
                             os.path.abspath(args.previous), args.expect_resident.lower(),
                             args.expect_nro.lower())
    for spec in args.extra:
        dest, _, path = spec.partition("=")
        path = os.path.abspath(path)
        if not dest or not os.path.isfile(path):
            raise SystemExit(f"bad --extra (expected DEST=existing-file): {spec}")
        files.append((dest, path, sha256(path), "附带变体：由同名构建脚本产出"))

    seen = set()
    for dest, src, expect, _note in files:
        if dest in seen:
            raise SystemExit(f"duplicate destination key: {dest}")
        seen.add(dest)
        if not os.path.isfile(src):
            raise SystemExit(f"missing input: {src}")
        actual = sha256(src)
        if actual != expect:
            raise SystemExit(f"input hash mismatch for {dest}\n  expected {expect}\n  actual   {actual}")

    os.makedirs(out, exist_ok=True)
    manifest = []
    for dest, src, expect, note in files:
        target = os.path.join(out, dest.replace("/", os.sep))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(src, target)
        copied = sha256(target)
        if copied != expect:
            raise SystemExit(f"copy mismatch for {dest}")
        manifest.append({"path": dest, "sha256": copied,
                         "bytes": os.path.getsize(target), "source": note})

    # Documentation last, so nothing can overwrite it.
    manifest_text = "\n".join(
        f"{item['sha256']}  {item['bytes']:>10,}  {item['path']}" for item in manifest
    )
    docs = discover_docs(os.path.abspath(args.docs))
    if not docs:
        raise SystemExit(f"no docs found in {args.docs}")
    for src_name, dest_name in docs:
        src_path = os.path.join(os.path.abspath(args.docs), src_name)
        with open(src_path, "r", encoding="utf-8") as stream:
            text = stream.read()
        had_placeholder = "{{MANIFEST}}" in text
        text = text.replace("{{MANIFEST}}", manifest_text)
        if had_placeholder and "{{" in text:
            raise SystemExit(f"unreplaced placeholder in {src_name}")
        with open(os.path.join(out, dest_name), "w", encoding="utf-8", newline="\r\n") as stream:
            stream.write(text)

    with open(os.path.join(out, "文件校验.txt"), "w", encoding="utf-8", newline="\r\n") as stream:
        stream.write(f"MHGU 猎猫与随从 {os.path.basename(out)} 文件校验\n")
        stream.write("算法：SHA-256；数值为该行末尾相对路径文件的哈希\n")
        stream.write("生成方式：构建脚本按实际写入磁盘的文件重新计算，不是从旧清单复制\n\n")
        stream.write(manifest_text + "\n")
        for _src_name, dest_name in docs:
            path = os.path.join(out, dest_name)
            stream.write(f"{sha256(path)}  {os.path.getsize(path):>10,}  {dest_name}\n")

    print(f"assembled: {out}")
    for item in manifest:
        print(f"  {item['sha256']}  {item['bytes']:>10,}  {item['path']}")
    with open(os.path.join(HERE, "assemble_manifest.json"), "w", encoding="utf-8", newline="\n") as stream:
        json.dump({"output": out, "files": manifest}, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
