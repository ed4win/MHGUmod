#!/usr/bin/env python3
"""Build MHGU 1.4 Palico defense + support-timing experiment ROM data.

Output goes to _work/palico_build. Never touches an existing delivery folder.

Scope of this build
------------------
1. ``otomo\\param\\airou_resident_param``: the eight tendency base-defense
   floats (indices 14..20 and 25) are multiplied by 2.00. This is the level
   *base defense multiplier*, not a doubling of the final panel value.
   Already confirmed in game: the palico ability screen shows the doubled
   values, which also proves this ARC is really loaded.
2. ``otomo\\support\\spt_act_base``: only support action ID 3 ("True Health
   Horn") has its timing fields replaced, per ``FIELD_TARGETS``. The record is
   24 bytes of packed serialization; see _work/verify_spt_act_base_layout.py.
3. ``otomo\\support\\spt_act_ot_*`` AI selection data is left at vanilla
   values (``APPLY_AI_WEIGHT_BOOST = False``).
4. HP, ot_lvl, the level HP table and acorn recovery are untouched.

The time unit of the ``mLotTime*`` / ``mReuseTime`` fields is NOT established.
Everything reported here is a raw stored integer; do not read it as seconds.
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
OUTPUT_ROOT = os.environ.get("MHGU_PALICO_OUT") or os.path.join(HERE, "palico_build")
RESIDENT_ENTRY = r"otomo\param\airou_resident_param"
SUPPORT_BASE_ENTRY = r"otomo\support\spt_act_base"
SUPPORT_PREFIX = "otomo\\support\\spt_act_ot_"

DEFENSE_FLOAT_INDICES = (14, 15, 16, 17, 18, 19, 20, 25)
DEFENSE_MULTIPLIER = 2.00

SUPPORT_BASE_HEADER = 8
SUPPORT_BASE_RECORD = 24

# Packed serialization offsets inside one 24-byte record.
SUPPORT_FIELDS = {
    "ActGroup": 0x08,
    "Kind": 0x09,
    "LotTimeType": 0x0A,
    "InitLotTime": 0x0B,
    "RelotTime": 0x0D,
    "ReuseTime": 0x0F,
    "MissLotAdd": 0x11,
}
SUPPORT_FIELD_WIDTH = {name: (1 if name in ("ActGroup", "Kind", "LotTimeType", "MissLotAdd") else 2)
                       for name in SUPPORT_FIELDS}

# Raw vanilla values, asserted before any write.
BASELINE = {3: {"InitLotTime": 180, "RelotTime": 20, "ReuseTime": 240}}

# Experiment history for support action ID 3 (True Health Horn):
#   round 1  {ReuseTime: 40}                     -> no visible change
#   round 2  {InitLotTime: 1, RelotTime: 1,
#             ReuseTime: 1}                      -> clearly more horns, and
#                                                   other support moves too
#   round 3  single-variable bisect -> {RelotTime: 1}
# Only the fields listed here are written; every other byte of every record is
# asserted unchanged.
FIELD_TARGETS = {3: {"RelotTime": 1}}


def _parse_targets(spec):
    """"3:InitLotTime=1,RelotTime=1;2:ReuseTime=1" -> {3: {...}, 2: {...}}"""
    targets = {}
    for group in spec.split(";"):
        group = group.strip()
        if not group:
            continue
        ident, _, rest = group.partition(":")
        ident = int(ident)
        fields = {}
        for item in rest.split(","):
            item = item.strip()
            if not item:
                continue
            name, _, value = item.partition("=")
            fields[name.strip()] = int(value)
        targets[ident] = fields
    return targets


_SPEC = os.environ.get("MHGU_SUPPORT_TARGETS")
if _SPEC is not None:
    # "none" builds the vanilla support table (defense change only), which is
    # what the measurement baseline needs.
    FIELD_TARGETS = {} if _SPEC.strip().lower() in ("", "none") else _parse_targets(_SPEC)

# Cap mode: MHGU_SUPPORT_CAP=60 plus MHGU_SUPPORT_IDS=1,2,3,... reduces every
# timing field of those skills to at most the cap. The L1 test proved that
# "cap at 60" is the balanced setting for ID 3, and this is the same rule.
CAP = None
if os.environ.get("MHGU_SUPPORT_CAP"):
    _ids = [int(x) for x in (os.environ.get("MHGU_SUPPORT_IDS") or "").replace(" ", "").split(",") if x]
    if not _ids:
        raise SystemExit("MHGU_SUPPORT_CAP requires MHGU_SUPPORT_IDS")
    CAP = {"value": int(os.environ["MHGU_SUPPORT_CAP"]), "ids": set(_ids)}

# Deliberately off; keep the code path for later use.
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


def read_field(table, at, name):
    width = SUPPORT_FIELD_WIDTH[name]
    return table[at] if width == 1 else struct.unpack_from("<H", table, at)[0]


TIMING_FIELDS = ("InitLotTime", "RelotTime", "ReuseTime")


def _cap_targets(table, count):
    """Build per-id targets by capping the three timing fields at CAP["value"].

    The L1 test (init 60 / relot 20 unchanged / reuse 60) is exactly
    "cap everything at 60", so the same rule generalises to other skills
    without needing a hand written table for each one.
    """
    targets = {}
    for index in range(count):
        start = SUPPORT_BASE_HEADER + index * SUPPORT_BASE_RECORD
        ident = struct.unpack_from("<I", table, start)[0]
        if ident not in CAP["ids"]:
            continue
        fields = {}
        for name in TIMING_FIELDS:
            old = read_field(table, start + SUPPORT_FIELDS[name], name)
            fields[name] = min(old, CAP["value"])
        targets[ident] = fields
    missing = sorted(set(CAP["ids"]) - set(targets))
    if missing:
        raise RuntimeError(f"cap mode: support IDs not found: {missing}")
    return targets


def patch_support_timing(original):
    if len(original) < SUPPORT_BASE_HEADER or original[:4] != bytes.fromhex("B8 1E 85 3F"):
        raise RuntimeError("spt_act_base header invalid")
    count = struct.unpack_from("<I", original, 4)[0]
    if len(original) != SUPPORT_BASE_HEADER + count * SUPPORT_BASE_RECORD:
        raise RuntimeError("spt_act_base record layout mismatch")

    targets = _cap_targets(original, count) if CAP else FIELD_TARGETS
    patched = bytearray(original)
    allowed = set()
    changes = []
    touched_ids = set()
    for target_id, fields in sorted(targets.items()):
        starts = [
            SUPPORT_BASE_HEADER + i * SUPPORT_BASE_RECORD
            for i in range(count)
            if struct.unpack_from("<I", original, SUPPORT_BASE_HEADER + i * SUPPORT_BASE_RECORD)[0] == target_id
        ]
        if len(starts) != 1:
            raise RuntimeError(f"support ID {target_id} occurrence count mismatch: {len(starts)}")
        start = starts[0]
        touched_ids.add(target_id)
        for name, new_value in fields.items():
            if name not in SUPPORT_FIELDS:
                raise RuntimeError(f"unknown support field: {name}")
            at = start + SUPPORT_FIELDS[name]
            old = read_field(original, at, name)
            expected = BASELINE.get(target_id, {}).get(name)
            if expected is not None and old != expected:
                raise RuntimeError(
                    f"support ID {target_id} baseline {name} unexpected: {old} (expected {expected})")
            width = SUPPORT_FIELD_WIDTH[name]
            if width == 1:
                patched[at] = new_value
            else:
                struct.pack_into("<H", patched, at, new_value)
            allowed.update(range(at, at + width))
            changes.append({
                "id": target_id,
                "field": name,
                "record_index": (start - SUPPORT_BASE_HEADER) // SUPPORT_BASE_RECORD,
                "field_offset_in_record": SUPPORT_FIELDS[name],
                "absolute_offset": at,
                "old_raw": old,
                "new_raw": new_value,
                "unit": "unknown; raw stored integer only",
            })
        changes[-1]["record_before"] = hexs(original[start:start + SUPPORT_BASE_RECORD])
        changes[-1]["record_after"] = hexs(patched[start:start + SUPPORT_BASE_RECORD])

    for offset, (before, after) in enumerate(zip(original, patched)):
        if before != after and offset not in allowed:
            raise AssertionError(f"spt_act_base unexpected byte changed: {offset:#x}")

    # every record that was not a target must be byte-identical
    for i in range(count):
        start = SUPPORT_BASE_HEADER + i * SUPPORT_BASE_RECORD
        rec_id = struct.unpack_from("<I", original, start)[0]
        if rec_id in touched_ids:
            continue
        if original[start:start + SUPPORT_BASE_RECORD] != patched[start:start + SUPPORT_BASE_RECORD]:
            raise AssertionError(f"non-target support record {rec_id} changed")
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
        "Palico defense / support-timing experiment build report",
        f"generated_utc: {report['generated_utc']}",
        "verification: ARC verify + reread + declared-field assertions = PASS",
        f"defense multiplier: {DEFENSE_MULTIPLIER:.2f} on tendency base defense floats "
        f"{list(DEFENSE_FLOAT_INDICES)}; HP / ot_lvl / level HP table / acorn recovery unchanged",
        "support timing fields: packed spt_act_base record offsets "
        "+0x0B mInitLotTime / +0x0D mRelotTime / +0x0F mReuseTime (u16)",
        "support timing unit: UNKNOWN - values below are raw stored integers, not seconds",
    ]
    for item in report["timing_changes"]:
        lines.append(
            f"  support ID {item['id']} {item['field']}: record {item['record_index']} "
            f"file+{item['absolute_offset']:#06x} raw {item['old_raw']} -> {item['new_raw']}"
        )
    lines.append(
        f"support AI selection data: {'boosted' if APPLY_AI_WEIGHT_BOOST else 'vanilla (boost disabled)'}"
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
    support_base_patched, timing_changes = patch_support_timing(support_base_original)
    resident_replacements = {RESIDENT_ENTRY: resident_patched, SUPPORT_BASE_ENTRY: support_base_patched}

    rebuild(resident_source, resident_output, resident_replacements)
    verify_output_archive(resident_source, resident_output, resident_replacements)

    out_data, _, out_map = archive_entries(resident_output)
    if body(out_data, out_map[SUPPORT_BASE_ENTRY])[0] != support_base_patched:
        raise AssertionError("support timing reread mismatch")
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
        "schema_version": 3,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "verification": {
            "arc_writer_verify": True,
            "archive_reread": True,
            "only_declared_fields_changed": True,
            "non_target_records_identical": True,
            "ot_lvl_unchanged": True,
            "ot_skl_unchanged": True,
            "hp_unchanged": True,
        },
        "resident": {"entry": RESIDENT_ENTRY, "multiplier": DEFENSE_MULTIPLIER, "changes": defense_changes},
        "support_base_entry": SUPPORT_BASE_ENTRY,
        "support_base_entry_sha256_in": sha256(support_base_original),
        "support_base_entry_sha256_out": sha256(support_base_patched),
        "timing_field_offsets": {
            change["field"]: change["field_offset_in_record"] for change in timing_changes
        },
        "cap_mode": None if not CAP else {"cap": CAP["value"], "ids": sorted(CAP["ids"])},
        "timing_changes": timing_changes,
        "ai_weight_boost_applied": APPLY_AI_WEIGHT_BOOST,
        "support_changes": support_changes,
        "outputs": sha_list,
    }
    write_reports(report)
    for item in sha_list:
        print(f"built and verified: {item['path']} sha256={item['sha256']}")
    for item in timing_changes:
        print(f"support ID {item['id']} {item['field']}: raw {item['old_raw']} -> {item['new_raw']} "
              f"at record+{item['field_offset_in_record']:#x} (file+{item['absolute_offset']:#06x})")


if __name__ == "__main__":
    main()
