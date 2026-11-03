#!/usr/bin/env python3
"""从 MHGU 1.4 原版 ARC 构建猎猫防御/支援权重补丁。

输出仅写入 _work/palico_build，不会接触任何成品目录。
"""

import hashlib
import json
import os
import struct
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from arc_tool import body, parse  # noqa: E402
from arc_writer import rebuild, verify  # noqa: E402

RESIDENT_REL = os.path.join("nativeNX", "loc", "arc", "resident.arc")
QUEST_REL = os.path.join("nativeNX", "arc", "otomo", "otomo_quest.arc")
SOURCE_ROOT = os.path.join(ROOT, "MHGU1.4解包")
OUTPUT_ROOT = os.path.join(HERE, "palico_build")
RESIDENT_ENTRY = r"otomo\param\airou_resident_param"
SUPPORT_PREFIX = "otomo\\support\\spt_act_ot_"

# airou_resident_param 的 26 个 float 中：七种基础倾向 + Beast 的防御倍率。
DEFENSE_FLOAT_INDICES = (14, 15, 16, 17, 18, 19, 20, 25)
DEFENSE_MULTIPLIER = 1.60
TARGET_PERCENT = {33: 120, 15: 115, 45: 115, 42: 120}
EXPECTED_TABLES = {
    33: {r"otomo\support\spt_act_ot_inst"},
    15: {r"otomo\support\spt_act_ot_inst"},
    45: {r"otomo\support\spt_act_ot_inst"},
    42: {r"otomo\support\spt_act_ot_far"},
}
HEADER_SIZE = 8
RECORD_SIZE = 17
WEIGHT_OFFSET = 12
WEIGHT_COUNT = 5


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def archive_entries(path):
    data, _, entries = parse(path)
    return data, entries, {entry[0]: entry for entry in entries}


def patch_resident_param(original):
    if len(original) != 0x8C or original[:4] != b"FUP\0":
        raise RuntimeError("airou_resident_param 格式/长度与预期不符")
    count = struct.unpack_from("<I", original, 0x0C)[0]
    if count != 26:
        raise RuntimeError(f"airou_resident_param float 数量异常: {count}")

    patched = bytearray(original)
    changes = []
    for index in DEFENSE_FLOAT_INDICES:
        offset = 0x24 + index * 4
        old = struct.unpack_from("<f", original, offset)[0]
        # 以原 float 值乘 1.60，再存回 IEEE-754 float32。
        struct.pack_into("<f", patched, offset, old * DEFENSE_MULTIPLIER)
        new = struct.unpack_from("<f", patched, offset)[0]
        changes.append({"float_index": index, "offset": offset, "old": old, "new": new})

    changed_offsets = {0x24 + i * 4 + j for i in DEFENSE_FLOAT_INDICES for j in range(4)}
    for offset, (old, new) in enumerate(zip(original, patched)):
        if old != new and offset not in changed_offsets:
            raise AssertionError(f"resident 参数发生越界修改: {offset:#x}")
    return bytes(patched), changes


def parse_support_table(name, data):
    if len(data) < HEADER_SIZE:
        raise RuntimeError(f"{name}: 表过短")
    count = struct.unpack_from("<I", data, 4)[0]
    expected_len = HEADER_SIZE + count * RECORD_SIZE
    if len(data) != expected_len:
        raise RuntimeError(f"{name}: 不是精确 17 字节记录表 ({len(data)} != {expected_len})")
    return count


def discover_target_ids(support_tables):
    found = {target_id: {} for target_id in TARGET_PERCENT}
    for name, data in support_tables.items():
        count = parse_support_table(name, data)
        for record_index in range(count):
            start = HEADER_SIZE + record_index * RECORD_SIZE
            support_id = data[start]
            if support_id in found:
                found[support_id].setdefault(name, []).append(record_index)

    for support_id, expected_tables in EXPECTED_TABLES.items():
        actual_tables = set(found[support_id])
        if actual_tables != expected_tables:
            raise RuntimeError(
                f"support ID {support_id} 表分布异常: "
                f"实际={sorted(actual_tables)}, 预期={sorted(expected_tables)}"
            )
        if not sum(len(rows) for rows in found[support_id].values()):
            raise RuntimeError(f"support ID {support_id} 不存在")
    return found


def rounded_percent(value, percent):
    # 正整数的四舍五入（half-up），避免 Python round 的 bankers rounding。
    return min(100, (value * percent + 50) // 100) if value else 0


def patch_support_table(name, original):
    count = parse_support_table(name, original)
    patched = bytearray(original)
    changes = []
    allowed_offsets = set()

    for record_index in range(count):
        start = HEADER_SIZE + record_index * RECORD_SIZE
        support_id = original[start]
        if support_id not in TARGET_PERCENT:
            continue
        percent = TARGET_PERCENT[support_id]
        old_weights = list(original[start + WEIGHT_OFFSET:start + WEIGHT_OFFSET + WEIGHT_COUNT])
        new_weights = [rounded_percent(value, percent) for value in old_weights]
        patched[start + WEIGHT_OFFSET:start + WEIGHT_OFFSET + WEIGHT_COUNT] = bytes(new_weights)
        allowed_offsets.update(range(start + WEIGHT_OFFSET, start + WEIGHT_OFFSET + WEIGHT_COUNT))
        changes.append({
            "table": name,
            "record_index": record_index,
            "support_id": support_id,
            "increase_percent": percent - 100,
            "old_weights": old_weights,
            "new_weights": new_weights,
        })

    for offset, (old, new) in enumerate(zip(original, patched)):
        if old != new and offset not in allowed_offsets:
            raise AssertionError(f"{name}: 非尾部权重字节被修改: {offset:#x}")
    return bytes(patched), changes


def verify_output_archive(source, output, replacements):
    verify(source, output, replacements)
    source_data, source_entries, source_map = archive_entries(source)
    output_data, output_entries, output_map = archive_entries(output)
    if [e[0] for e in source_entries] != [e[0] for e in output_entries]:
        raise AssertionError("重新读取时 ARC 条目列表变化")
    for name in source_map:
        old = body(source_data, source_map[name])[0]
        new = body(output_data, output_map[name])[0]
        expected = replacements.get(name, old)
        if new != expected:
            raise AssertionError(f"重新读取内容验证失败: {name}")
        if name not in replacements and new != old:
            raise AssertionError(f"非目标条目变化: {name}")


def write_reports(report):
    json_path = os.path.join(OUTPUT_ROOT, "change_report.json")
    text_path = os.path.join(OUTPUT_ROOT, "change_report.txt")
    with open(json_path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")

    lines = [
        "Palico defense/support build report",
        f"generated_utc: {report['generated_utc']}",
        f"source_root: {report['source_root']}",
        f"output_root: {report['output_root']}",
        "verification: arc_writer.verify + parsed body reread + byte-scope assertions = PASS",
        "",
        "resident.arc / otomo\\param\\airou_resident_param",
        "defense float multiplier: 1.60 (HP and ot_lvl untouched)",
    ]
    for item in report["resident"]["changes"]:
        lines.append(
            f"  index {item['float_index']:2d} offset 0x{item['offset']:02X}: "
            f"{item['old']:.9g} -> {item['new']:.9g}"
        )
    lines.extend(["", "otomo_quest.arc target ID table discovery"])
    for support_id in (33, 15, 45, 42):
        tables = report["support_id_locations"][str(support_id)]
        rendered = ", ".join(f"{name} records={rows}" for name, rows in tables.items())
        lines.append(f"  ID {support_id}: {rendered}")
    lines.extend(["", "support tail-weight changes (zero remains zero; rounded half-up; capped at 100)"])
    for item in report["support_changes"]:
        lines.append(
            f"  {item['table']} record {item['record_index']} ID {item['support_id']} "
            f"+{item['increase_percent']}%: {item['old_weights']} -> {item['new_weights']}"
        )
    lines.extend(["", "outputs"])
    for item in report["outputs"]:
        lines.append(f"  {item['path']} sha256={item['sha256']}")
    with open(text_path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")
    return json_path, text_path


def main():
    resident_source = os.path.join(SOURCE_ROOT, RESIDENT_REL)
    quest_source = os.path.join(SOURCE_ROOT, QUEST_REL)
    resident_output = os.path.join(OUTPUT_ROOT, RESIDENT_REL)
    quest_output = os.path.join(OUTPUT_ROOT, QUEST_REL)

    resident_data, _, resident_map = archive_entries(resident_source)
    if RESIDENT_ENTRY not in resident_map:
        raise RuntimeError(f"缺少条目: {RESIDENT_ENTRY}")
    resident_original = body(resident_data, resident_map[RESIDENT_ENTRY])[0]
    resident_patched, defense_changes = patch_resident_param(resident_original)
    resident_replacements = {RESIDENT_ENTRY: resident_patched}

    quest_data, _, quest_map = archive_entries(quest_source)
    support_tables = {
        name: body(quest_data, entry)[0]
        for name, entry in quest_map.items()
        if name.startswith(SUPPORT_PREFIX)
    }
    locations = discover_target_ids(support_tables)
    quest_replacements = {}
    support_changes = []
    for name, original in support_tables.items():
        patched, changes = patch_support_table(name, original)
        if changes:
            quest_replacements[name] = patched
            support_changes.extend(changes)

    rebuild(resident_source, resident_output, resident_replacements)
    verify_output_archive(resident_source, resident_output, resident_replacements)
    rebuild(quest_source, quest_output, quest_replacements)
    verify_output_archive(quest_source, quest_output, quest_replacements)

    # 明确验证 ot_lvl 的解压内容没有变化；它并非 replacements 的一部分。
    ot_lvl = r"otomo\ot_lvl"
    out_resident_data, _, out_resident_map = archive_entries(resident_output)
    if body(resident_data, resident_map[ot_lvl])[0] != body(out_resident_data, out_resident_map[ot_lvl])[0]:
        raise AssertionError("ot_lvl 发生变化")

    outputs = []
    for path in (resident_output, quest_output):
        with open(path, "rb") as stream:
            outputs.append({"path": os.path.relpath(path, OUTPUT_ROOT).replace(os.sep, "/"), "sha256": sha256(stream.read())})

    report = {
        "schema_version": 1,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "source_root": os.path.relpath(SOURCE_ROOT, ROOT).replace(os.sep, "/"),
        "output_root": os.path.relpath(OUTPUT_ROOT, ROOT).replace(os.sep, "/"),
        "verification": {
            "arc_writer_verify": True,
            "archive_reread": True,
            "only_declared_entries_changed": True,
            "only_declared_fields_changed": True,
            "ot_lvl_unchanged": True,
            "hp_unchanged": True,
        },
        "resident": {
            "entry": RESIDENT_ENTRY,
            "multiplier": DEFENSE_MULTIPLIER,
            "changes": defense_changes,
        },
        "support_id_locations": {
            str(support_id): tables for support_id, tables in locations.items()
        },
        "support_changes": support_changes,
        "outputs": outputs,
    }
    json_path, text_path = write_reports(report)
    print(f"Built and verified: {resident_output}")
    print(f"Built and verified: {quest_output}")
    print(f"Reports: {json_path}, {text_path}")


if __name__ == "__main__":
    main()
