#!/usr/bin/env python3
"""构建猎猫综合版 ROM 数据（输出到 _work/prowler_build）。

基于 MHGU 1.4 原版 w15.arc 重建数值数据；动作派生恢复 MHGU 1.4 原版，仅保留收刀特殊攻击键使用回家玉。
不会修改现有成品目录。
"""

import hashlib
import json
import os
import shutil
import struct
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from arc_tool import parse, body  # noqa: E402
from arc_writer import rebuild, verify  # noqa: E402

VANILLA_ARC = os.path.join(os.environ.get("MHGU_SRC_ROOT") or os.path.join(ROOT, "MHGU1.4解包"), "nativeNX", "arc")
OUT_ROOT = os.path.join(HERE, "prowler_build")
W15_REL = os.path.join("player", "quest", "w15.arc")
W15M_REL = os.path.join("player", "quest", "w15_m.arc")
COM_REL = os.path.join("shell", "ot", "com.arc")
HITDATA = (r"player\hit\pl_we15_slash_hitdata", r"player\hit\pl_we15_strike_hitdata")
PARAM = r"player\param\pl_w15"
SUPPORT = r"player\param\w15_support_value"

MV_PERCENT = 115
ELEMENT_PERCENT = 110
ATTACK_GAUGE_PERCENT = 120
ATTACK_GAUGE_RECORDS = range(4)  # Melee/Melee2/Ranged/Ranged2


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def round_signed_percent(value, percent):
    if value >= 0:
        return (value * percent + 50) // 100
    return -((-value * percent + 50) // 100)


def patch_hitdata(name, original):
    if original[:4] != b"HDP\0" or len(original) < 0x10 or (len(original) - 0x10) % 0x38:
        raise RuntimeError(f"{name}: HDP 格式/长度异常")
    count = struct.unpack_from("<I", original, 8)[0]
    if count != (len(original) - 0x10) // 0x38:
        raise RuntimeError(f"{name}: 记录数异常")
    patched = bytearray(original)
    changes = []
    allowed = set()
    for i in range(count):
        start = 0x10 + i * 0x38
        old_mv = struct.unpack_from("<h", original, start + 0x04)[0]
        new_mv = old_mv
        if old_mv > 0:
            new_mv = min(32767, round_signed_percent(old_mv, MV_PERCENT))
            struct.pack_into("<h", patched, start + 0x04, new_mv)
            allowed.update((start + 0x04, start + 0x05))

        old_element = struct.unpack_from("<f", original, start + 0x28)[0]
        new_element = old_element
        # 原版猎猫属性修正集中在 0.3~1.0；只处理有限正常正值，拒绝 NaN/异常值。
        if 0.0 < old_element <= 4.0:
            struct.pack_into("<f", patched, start + 0x28, old_element * ELEMENT_PERCENT / 100.0)
            new_element = struct.unpack_from("<f", patched, start + 0x28)[0]
            allowed.update(range(start + 0x28, start + 0x2C))

        if new_mv != old_mv or new_element != old_element:
            changes.append({
                "record": i,
                "mv_old": old_mv,
                "mv_new": new_mv,
                "element_old": old_element,
                "element_new": new_element,
            })

        # 明确断言误判字段和异常倍率完全不动。
        if patched[start + 0x26:start + 0x28] != original[start + 0x26:start + 0x28]:
            raise AssertionError(f"{name} record {i}: +0x26/+0x27 被意外修改")
        if patched[start + 0x2C:start + 0x30] != original[start + 0x2C:start + 0x30]:
            raise AssertionError(f"{name} record {i}: +0x2C 异常倍率被意外修改")

    for off, (old, new) in enumerate(zip(original, patched)):
        if old != new and off not in allowed:
            raise AssertionError(f"{name}: 越界修改 {off:#x}")
    return bytes(patched), changes


def patch_support(original):
    if len(original) != 8 + 19 * 36:
        raise RuntimeError(f"w15_support_value 长度异常: {len(original)}")
    count = struct.unpack_from("<I", original, 4)[0]
    if count != 19:
        raise RuntimeError(f"w15_support_value 记录数异常: {count}")
    patched = bytearray(original)
    changes = []
    allowed = set()
    for i in ATTACK_GAUGE_RECORDS:
        start = 8 + i * 36
        gain_old = struct.unpack_from("<i", original, start)[0]
        if gain_old != 0:
            raise RuntimeError(f"攻击槽记录 {i} 的 GaugeGain 不再为 0，拒绝按当前方案构建")
        old_rates = list(struct.unpack_from("<8f", original, start + 4))
        new_rates = []
        for j, old in enumerate(old_rates):
            new = old * ATTACK_GAUGE_PERCENT / 100.0
            struct.pack_into("<f", patched, start + 4 + j * 4, new)
            new_rates.append(struct.unpack_from("<f", patched, start + 4 + j * 4)[0])
            allowed.update(range(start + 4 + j * 4, start + 8 + j * 4))
        changes.append({"record": i, "gain_unchanged": gain_old, "rates_old": old_rates, "rates_new": new_rates})
    for off, (old, new) in enumerate(zip(original, patched)):
        if old != new and off not in allowed:
            raise AssertionError(f"w15_support_value 越界修改 {off:#x}")
    return bytes(patched), changes


def verify_reread(source, output, replacements):
    verify(source, output, replacements)
    od, _, oe = parse(output)
    om = {e[0]: e for e in oe}
    sd, _, se = parse(source)
    sm = {e[0]: e for e in se}
    if list(sm) != list(om):
        raise AssertionError("w15.arc 条目列表变化")
    for name in sm:
        actual = body(od, om[name])[0]
        expected = replacements.get(name, body(sd, sm[name])[0])
        if actual != expected:
            raise AssertionError(f"重读失败: {name}")


def main():
    source = os.path.join(VANILLA_ARC, W15_REL)
    output = os.path.join(OUT_ROOT, "nativeNX", "arc", W15_REL)
    data, _, entries = parse(source)
    byname = {e[0]: e for e in entries}
    replacements = {}
    hit_reports = {}
    for name in HITDATA:
        patched, changes = patch_hitdata(name, body(data, byname[name])[0])
        replacements[name] = patched
        hit_reports[name] = changes

    support_patched, support_changes = patch_support(body(data, byname[SUPPORT])[0])
    replacements[SUPPORT] = support_patched

    param_original = body(data, byname[PARAM])[0]
    param = bytearray(param_original)
    speed_old = struct.unpack_from("<f", param, 0x84)[0]
    regen_old = struct.unpack_from("<f", param, 0x27C)[0]
    if speed_old != 8.0 or regen_old != 240.0:
        raise RuntimeError(f"pl_w15 基线异常: speed={speed_old}, regen={regen_old}")
    struct.pack_into("<f", param, 0x84, 16.0)
    struct.pack_into("<f", param, 0x27C, 160.0)
    replacements[PARAM] = bytes(param)

    rebuild(source, output, replacements)
    verify_reread(source, output, replacements)

    # Restore original move derivations and retain only the return-home-ball command.
    w15m_source = os.path.join(VANILLA_ARC, W15M_REL)
    w15m_output = os.path.join(OUT_ROOT, "nativeNX", "arc", W15M_REL)
    w15m_data, _, w15m_entries = parse(w15m_source)
    w15m_map = {e[0]: e for e in w15m_entries}
    return_cmd = r"player\cmd\com\plcmd_com_0x0010_800a"
    if return_cmd not in w15m_map:
        raise RuntimeError(f"原版 w15_m.arc 缺少回家玉指令: {return_cmd}")
    cmd = bytearray(body(w15m_data, w15m_map[return_cmd])[0])
    if len(cmd) < 0x200:
        raise RuntimeError("回家玉指令长度异常")
    struct.pack_into("<H", cmd, 0x1FE, 85)
    rebuild(w15m_source, w15m_output, {return_cmd: bytes(cmd)})
    verify_reread(w15m_source, w15m_output, {return_cmd: bytes(cmd)})

    copied = [w15m_output]
    src = os.path.join(VANILLA_ARC, COM_REL)
    dst = os.path.join(OUT_ROOT, "nativeNX", "arc", COM_REL)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    copied.append(dst)

    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "verification": "PASS: arc_writer.verify + reread + field-scope assertions",
        "hitdata": hit_reports,
        "support": support_changes,
        "param": {"burrow_speed": [speed_old, 16.0], "passive_gauge_interval": [regen_old, 160.0], "attack_gauge_multiplier": ATTACK_GAUGE_PERCENT},
        "explicitly_unchanged": ["hitdata +0x26/+0x27", "hitdata +0x2C ailment multiplier"],
        "outputs": [],
    }
    for path in [output] + copied:
        report["outputs"].append({"path": os.path.relpath(path, OUT_ROOT).replace(os.sep, "/"), "sha256": sha256_file(path)})
    os.makedirs(OUT_ROOT, exist_ok=True)
    with open(os.path.join(OUT_ROOT, "change_report.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    with open(os.path.join(OUT_ROOT, "change_report.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("猎猫综合版 ROM 构建报告\n")
        f.write("验证：arc_writer.verify + 重新读取 + 字段范围断言 = PASS\n")
        f.write("物理 MV：非零记录 ×1.15\n属性倍率 +0x28：×1.10\n")
        f.write("+0x26/+0x27：保持原版；+0x2C 异常倍率：保持原版\n")
        f.write("攻击获得支援槽：w15_support_value 记录 0-3 的八倾向倍率 ×1.20\n")
        f.write("缩地速度：8 -> 16；被动支援槽间隔：240 -> 160\n")
        f.write("w15_m.arc：恢复原版动作派生，仅收刀特殊攻击键 -> 回家玉(85)；com.arc：原版\n")
        for item in report["outputs"]:
            f.write(f"{item['path']} sha256={item['sha256']}\n")
    print("Built and verified:", OUT_ROOT)


if __name__ == "__main__":
    main()
