#!/usr/bin/env python3
"""组装独立的猎猫与随从综合测试版。"""
import hashlib
import os
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "猎猫与随从综合测试版")
BASE = os.path.join(ROOT, "猎猫顺手版")
PROWLER = os.path.join(ROOT, "_work", "prowler_build", "nativeNX")
PALICO = os.path.join(ROOT, "_work", "palico_build", "nativeNX")
NRO = r"C:\Users\qingl\AppData\Local\mhgu-prowler-sa-build\sa_gp.nro"


def copy_tree_contents(src, dst):
    for base, dirs, files in os.walk(src):
        rel = os.path.relpath(base, src)
        target = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(target, exist_ok=True)
        for name in files:
            shutil.copy2(os.path.join(base, name), os.path.join(target, name))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    # 先复制 Forge/exefs 等运行前置，再以本次重建数据覆盖旧 ARC。
    copy_tree_contents(BASE, OUT)
    copy_tree_contents(PROWLER, os.path.join(OUT, "romfs", "nativeNX"))
    copy_tree_contents(PALICO, os.path.join(OUT, "romfs", "nativeNX"))
    plugin = os.path.join(OUT, "romfs", "nativeNX", "plugins", "prowler_sa.nro")
    os.makedirs(os.path.dirname(plugin), exist_ok=True)
    shutil.copy2(NRO, plugin)

    expected = {
        "romfs/nativeNX/arc/player/quest/w15.arc": "_work/prowler_build/nativeNX/arc/player/quest/w15.arc",
        "romfs/nativeNX/arc/player/quest/w15_m.arc": "_work/prowler_build/nativeNX/arc/player/quest/w15_m.arc",
        "romfs/nativeNX/arc/shell/ot/com.arc": "_work/prowler_build/nativeNX/arc/shell/ot/com.arc",
        "romfs/nativeNX/loc/arc/resident.arc": "_work/palico_build/nativeNX/loc/arc/resident.arc",
        "romfs/nativeNX/arc/otomo/otomo_quest.arc": "_work/palico_build/nativeNX/arc/otomo/otomo_quest.arc",
    }
    lines = ["综合测试版文件校验"]
    for rel, source_rel in expected.items():
        dest = os.path.join(OUT, *rel.split("/"))
        source = os.path.join(ROOT, *source_rel.split("/"))
        if open(dest, "rb").read() != open(source, "rb").read():
            raise AssertionError(f"组装文件不一致: {rel}")
        lines.append(f"{rel} sha256={sha256(dest)}")
    if open(plugin, "rb").read() != open(NRO, "rb").read():
        raise AssertionError("插件复制不一致")
    lines.append(f"romfs/nativeNX/plugins/prowler_sa.nro sha256={sha256(plugin)} size={os.path.getsize(plugin)}")
    with open(os.path.join(OUT, "文件校验.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("Assembled:", OUT)


if __name__ == "__main__":
    main()
