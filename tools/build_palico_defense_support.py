#!/usr/bin/env python3
"""Build MHGU 1.4 Palico defense + single-skill support cooldown experiment.

Output goes to _work/palico_build. Never touches an existing delivery folder.

Scope of this build
------------------
1. ``otomo\\param\\airou_resident_param``: the eight tendency base-defense
   floats (indices 14..20 and 25) are multiplied by 2.00. This is the level
   *base defense multiplier*, not a doubling of the final panel value.
2. ``otomo\\support\\spt_act_base``: only support action ID 3 ("True Health
   Horn") gets its ``mReuseTime`` field replaced by a low experiment value.
   The field is the packed-serialization offset +0x0F inside the 24-byte
   record; see _work/verify_spt_act_base_layout.py for the layout proof.
3. ``otomo\\support\\spt_act_ot_*`` AI selection weights are left at the
   vanilla values by default (``APPLY_AI_WEIGHT_BOOST = False``) so the
   cooldown experiment is not confounded by an AI weighting change.
4. HP, ot_lvl, the level HP table and acorn recovery are untouched.

The time unit of ``mReuseTime`` is NOT established. Everything reported here
is a raw stored integer; do not read it as seconds.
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
SOURCE_ROOT = os.environ.get("MHGU_SRC_ROOT") or os.path.join(ROOT, "MHGU1.4解包")
OUTPUT_ROOT = os.path.join(HERE, "palico_build")
RESIDENT_ENTRY = r"otomo\param\airou_resident_param"
SUPPORT_BASE_ENTRY = r"otomo\support\spt_act_base"
SUPPORT_PREFIX = "otomo\\support\\spt_act_ot_"

DEFENSE_FLOAT_INDICES = (14, 15, 16, 17, 18, 19, 20, 25)
DEFENSE_MULTIPLIER = 2.00

SUPPORT_BASE_HEADER = 8
SUPPORT_BASE_RECORD = 24
# Packed serialization offset of mReuseTime inside one 24-byte record.
SUPPORT_BASE_REUSE_OFFSET = 0x0F
# Raw stored values in the untouched 1.4 file, used as a hard baseline.
EXPECTED_REUSE = {3: 240}
# ID -> new raw value. One skill only, per the current experiment plan.
COOLDOWN_TARGETS = {3: 40}

# Deliberately off for this experiment; keep the code path for later use.
APPLY_AI_WEIGHT_BOOST = False
TARGET_PERCENT = {33: 120, 15: 115, 45: 115, 42: 120}
EXPECTED_TABLES = {
    33: {r"otomo\support\spt_act_ot_inst"},
    15: {r"otomo\support\spt_act_ot_inst"},
    45: {r"otomo\support\spt_act_ot_inst"},
    42: {r"otomo\support\spt_act_ot_far"},
}

HEADER_SIZE = 8
WEIGHT_RECORD_SIZE = 17
WEIGHT_OFFSET = 12
WEIGHT_COUNT = 5


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def hexs(blob):
    return " ".join("%02x" % b for b in bytearray(blob))


def archive_entries(path):
    data, _, entries = parse(path)
    return data, entries, {entry[0]: entry for entry in entries}


def patch_resident_param(original):
    if len(original) != 0x8C or original[:4] != b"FUP\0":
        raise RuntimeError("airou_resident_param format/length mismatch")
    count = struct.unpack_from("<I", original, 0x0C)[0]
    if count != 26:
        raise RuntimeError(f"airou_resident_param float count mismatch: {count}")
    patched = bytearray(original)
    changes = []
    for index in DEFENSE_FLOAT_INDICES:
        offset = 0x24 + index * 4
        old = struct.unpack_from("<f", original, offset)[0]
        struct.pack_into("<f", patched, offset, old * DEFENSE_MULTIPLIER)
        new = struct.unpack_from("<f", patched, offset)[0]
        changes.append({"float_index": index, "offset": offset, "old": old, "new": new})
    allowed = {0x24 + i * 4 + j for i in DEFENSE_FLOAT_INDICES for j in range(4)}
    for offset, (old, new) in enumerate(zip(original, patched)):
        if old != new and offset not in allowed:
            raise AssertionError(f"resident param unexpected byte changed: {offset:#x}")
    return bytes(patched), changes


def patch_support_cooldowns(original):
    if len(original) < SUPPORT_BASE_HEADER or original[:4] != bytes.fromhex("B8 1E 85 3F"):
        raise RuntimeError("spt_act_base header invalid")
    count = struct.unpack_from("<I", original, 4)[0]
    if len(original) != SUPPORT_BASE_HEADER + count * SUPPORT_BASE_RECORD:
        raise RuntimeError("spt_act_base record layout mismatch")

    patched = bytearray(original)
    allowed = set()
    changes = []
    for target_id, new_value in sorted(COOLDOWN_TARGETS.items()):
        starts = [
            SUPPORT_BASE_HEADER + i * SUPPORT_BASE_RECORD
            for i in range(count)
            if struct.unpack_from("<I", original, SUPPORT_BASE_HEADER + i * SUPPORT_BASE_RECORD)[0] == target_id
        ]
        if len(starts) != 1:
            raise RuntimeError(f"support ID {target_id} occurrence count mismatch: {len(starts)}")
        start = starts[0]
        at = start + SUPPORT_BASE_REUSE_OFFSET
        old = struct.unpack_from("<H", original, at)[0]
        expected = EXPECTED_REUSE.get(target_id)
        if expected is not None and old != expected:
            raise RuntimeError(f"support ID {target_id} baseline mReuseTime unexpected: {old} (expected {expected})")
        struct.pack_into("<H", patched, at, new_value)
        allowed.update((at, at + 1))
        changes.append({
            "id": target_id,
            "record_index": (start - SUPPORT_BASE_HEADER) // SUPPORT_BASE_RECORD,
            "record_start": start,
            "field_offset_in_record": SUPPORT_BASE_REUSE_OFFSET,
            "absolute_offset": at,
            "old_raw": old,
            "new_raw": new_value,
            "record_before": hexs(original[start:start + SUPPORT_BASE_RECORD]),
            "record_after": hexs(patched[start:start + SUPPORT_BASE_RECORD]),
            "unit": "unknown; raw stored integer only",
        })

    for target_id in COOLDOWN_TARGETS:
        other_old = [
            struct.unpack_from("<H", original, SUPPORT_BASE_HEADER + i * SUPPORT_BASE_RECORD + SUPPORT_BASE_REUSE_OFFSET)[0]
            for i in range(count)
            if struct.unpack_from("<I", original, SUPPORT_BASE_HEADER + i * SUPPORT_BASE_RECORD)[0] != target_id
        ]
        untouched = [
            struct.unpack_from("<H", patched, SUPPORT_BASE_HEADER + i * SUPPORT_BASE_RECORD + SUPPORT_BASE_REUSE_OFFSET)[0]
            for i in range(count)
            if struct.unpack_from("<I", original, SUPPORT_BASE_HEADER + i * SUPPORT_BASE_RECORD)[0] != target_id
        ]
        if other_old != untouched:
            raise AssertionError("a non-target support reuse time changed")

    for offset, (before, after) in enumerate(zip(original, patched)):
        if before != after and offset not in allowed:
            raise AssertionError(f"spt_act_base unexpected byte changed: {offset:#x}")
    return bytes(patched), changes


def parse_support_table(name, data):
    if len(data) < HEADER_SIZE:
        raise RuntimeError(f"{name}: table too short")
    count = struct.unpack_from("<I", data, 4)[0]
    if len(data) != HEADER_SIZE + count * WEIGHT_RECORD_SIZE:
        raise RuntimeError(f"{name}: invalid 17-byte record table")
    return count


def discover_target_ids(support_tables):
    found = {target_id: {} for target_id in TARGET_PERCENT}
    for name, data in support_tables.items():
        for record_index in range(parse_support_table(name, data)):
            start = HEADER_SIZE + record_index * WEIGHT_RECORD_SIZE
            support_id = data[start]
            if support_id in found:
                found[support_id].setdefault(name, []).append(record_index)
    for support_id, expected_tables in EXPECTED_TABLES.items():
        actual_tables = set(found[support_id])
        if actual_tables != expected_tables or not any(found[support_id].values()):
            raise RuntimeError(f"support ID {support_id} table distribution mismatch: {actual_tables}")
    return found


def rounded_percent(value, percent):
    return min(100, (value * percent + 50) // 100) if value else 0


def patch_support_table(name, original):
    count = parse_support_table(name, original)
    patched = bytearray(original)
    changes = []
    allowed = set()
    for record_index in range(count):
        start = HEADER_SIZE + record_index * WEIGHT_RECORD_SIZE
        support_id = original[start]
        if support_id not in TARGET_PERCENT:
            continue
        percent = TARGET_PERCENT[support_id]
        old_weights = list(original[start + WEIGHT_OFFSET:start + WEIGHT_OFFSET + WEIGHT_COUNT])
        new_weights = [rounded_percent(value, percent) for value in old_weights]
        patched[start + WEIGHT_OFFSET:start + WEIGHT_OFFSET + WEIGHT_COUNT] = bytes(new_weights)
        allowed.update(range(start + WEIGHT_OFFSET, start + WEIGHT_OFFSET + WEIGHT_COUNT))
        changes.append({"table": name, "record_index": record_index, "support_id": support_id,
                        "increase_percent": percent - 100, "old_weights": old_weights, "new_weights": new_weights})
    for offset, (old, new) in enumerate(zip(original, patched)):
        if old != new and offset not in allowed:
            raise AssertionError(f"{name}: non-weight byte changed: {offset:#x}")
    return bytes(patched), changes


def verify_output_archive(source, output, replacements):
    verify(source, output, replacements)
    sd, _, se = parse(source)
    od, _, oe = parse(output)
    sm, om = {e[0]: e for e in se}, {e[0]: e for e in oe}
    if list(sm) != list(om):
        raise AssertionError("ARC entry list changed")
    for name, entry in sm.items():
        expected = replacements.get(name, body(sd, entry)[0])
        if body(od, om[name])[0] != expected:
            raise AssertionError(f"ARC reread mismatch: {name}")


def write_reports(report):
    os.makedirs(OUTPUT_ROOT, exist_ok=True)
    json_path = os.path.join(OUTPUT_ROOT, "change_report.json")
    text_path = os.path.join(OUTPUT_ROOT, "change_report.txt")
    with open(json_path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    lines = [
        "Palico defense / support cooldown experiment build report",
        f"generated_utc: {report['generated_utc']}",
        "verification: ARC verify + reread + declared-field assertions = PASS",
        f"defense multiplier: {DEFENSE_MULTIPLIER:.2f} on tendency base defense floats "
        f"{list(DEFENSE_FLOAT_INDICES)}; HP / ot_lvl / level HP table / acorn recovery unchanged",
        "support cooldown field: packed spt_act_base record offset +0x0F (mReuseTime, u16)",
        "support cooldown unit: UNKNOWN - values below are raw stored integers, not seconds",
    ]
    for item in report["cooldown_changes"]:
        lines.append(
            f"  support ID {item['id']}: record {item['record_index']} "
            f"file+{item['absolute_offset']:#06x} raw {item['old_raw']} -> {item['new_raw']}"
        )
    lines.append(
        f"support AI selection weights: {'boosted' if APPLY_AI_WEIGHT_BOOST else 'vanilla (boost disabled)'}"
    )
    lines.append("outputs:")
    lines.extend(f"  {item['path']} sha256={item['sha256']}" for item in report["outputs"])
    with open(text_path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")
    return json_path, text_path


def main():
    resident_source = os.path.join(SOURCE_ROOT, RESIDENT_REL)
    quest_source = os.path.join(SOURCE_ROOT, QUEST_REL)
    resident_output = os.path.join(OUTPUT_ROOT, RESIDENT_REL)
    quest_output = os.path.join(OUTPUT_ROOT, QUEST_REL)

    resident_data, _, resident_map = archive_entries(resident_source)
    if RESIDENT_ENTRY not in resident_map or SUPPORT_BASE_ENTRY not in resident_map:
        raise RuntimeError("required resident ARC entry missing")
    resident_patched, defense_changes = patch_resident_param(body(resident_data, resident_map[RESIDENT_ENTRY])[0])
    support_base_original = body(resident_data, resident_map[SUPPORT_BASE_ENTRY])[0]
    support_base_patched, cooldown_changes = patch_support_cooldowns(support_base_original)
    resident_replacements = {RESIDENT_ENTRY: resident_patched, SUPPORT_BASE_ENTRY: support_base_patched}

    rebuild(resident_source, resident_output, resident_replacements)
    verify_output_archive(resident_source, resident_output, resident_replacements)

    out_data, _, out_map = archive_entries(resident_output)
    if body(out_data, out_map[SUPPORT_BASE_ENTRY])[0] != support_base_patched:
        raise AssertionError("support cooldown reread mismatch")
    if body(out_data, out_map[RESIDENT_ENTRY])[0] != resident_patched:
        raise AssertionError("resident param reread mismatch")
    for unchanged in (r"otomo\ot_lvl", r"otomo\ot_skl"):
        if unchanged not in resident_map:
            raise RuntimeError(f"baseline entry missing: {unchanged}")
        if body(out_data, out_map[unchanged])[0] != body(resident_data, resident_map[unchanged])[0]:
            raise AssertionError(f"{unchanged} changed")

    outputs = [resident_output]
    support_changes = []
    if APPLY_AI_WEIGHT_BOOST:
        quest_data, _, quest_map = archive_entries(quest_source)
        support_tables = {name: body(quest_data, e)[0] for name, e in quest_map.items() if name.startswith(SUPPORT_PREFIX)}
        discover_target_ids(support_tables)
        quest_replacements = {}
        for name, original in support_tables.items():
            patched, changes = patch_support_table(name, original)
            if changes:
                quest_replacements[name] = patched
                support_changes.extend(changes)
        rebuild(quest_source, quest_output, quest_replacements)
        verify_output_archive(quest_source, quest_output, quest_replacements)
        outputs.append(quest_output)

    sha_list = []
    for path in outputs:
        with open(path, "rb") as stream:
            sha_list.append({
                "path": os.path.relpath(path, OUTPUT_ROOT).replace(os.sep, "/"),
                "sha256": sha256(stream.read()),
            })

    report = {
        "schema_version": 2,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "verification": {
            "arc_writer_verify": True,
            "archive_reread": True,
            "only_declared_fields_changed": True,
            "other_support_reuse_unchanged": True,
            "ot_lvl_unchanged": True,
            "ot_skl_unchanged": True,
            "hp_unchanged": True,
        },
        "resident": {"entry": RESIDENT_ENTRY, "multiplier": DEFENSE_MULTIPLIER, "changes": defense_changes},
        "support_base_entry": SUPPORT_BASE_ENTRY,
        "support_base_entry_sha256_in": sha256(support_base_original),
        "support_base_entry_sha256_out": sha256(support_base_patched),
        "cooldown_field_offset_in_record": SUPPORT_BASE_REUSE_OFFSET,
        "cooldown_changes": cooldown_changes,
        "ai_weight_boost_applied": APPLY_AI_WEIGHT_BOOST,
        "support_changes": support_changes,
        "outputs": sha_list,
    }
    write_reports(report)
    for item in sha_list:
        print(f"built and verified: {item['path']} sha256={item['sha256']}")
    for item in cooldown_changes:
        print(f"support ID {item['id']}: raw {item['old_raw']} -> {item['new_raw']} "
              f"at record+{item['field_offset_in_record']:#x} (file+{item['absolute_offset']:#06x})")


if __name__ == "__main__":
    main()
