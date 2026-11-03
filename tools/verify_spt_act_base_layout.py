#!/usr/bin/env python3
"""Independently verify the packed serialization layout of otomo\\support\\spt_act_base.

Read-only. Prints every record decoded under the candidate packed layout and
runs consistency checks that would fail if the field boundaries were wrong.
"""

import hashlib
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from arc_tool import body, parse  # noqa: E402

ROOT = os.path.dirname(HERE)
RESIDENT = os.path.join(ROOT, "MHGU1.4解包", "nativeNX", "loc", "arc", "resident.arc")
ENTRY = r"otomo\support\spt_act_base"
MAGIC = bytes.fromhex("B8 1E 85 3F")

# Packed layout = sum of declared field widths in declaration order.
# cOtSupportActionBase in mhgu_dti_dump.h:
#   mIndex u32, mSortId u16, mSupportGaugeCost u16, mSupportActGroup u8,
#   mSupportKind u8, mLotTimeType u8, mInitLotTime u16, mRelotTime u16,
#   mReuseTime u16, mMissLotAdd u8, mIconType u8, mIconCol u8, mClearEnemy s32
# 4+2+2+1+1+1+2+2+2+1+1+1+4 = 24
FIELDS = [
    ("Index", 0x00, "u32"),
    ("SortId", 0x04, "u16"),
    ("SupportGaugeCost", 0x06, "u16"),
    ("SupportActGroup", 0x08, "u8"),
    ("SupportKind", 0x09, "u8"),
    ("LotTimeType", 0x0A, "u8"),
    ("InitLotTime", 0x0B, "u16"),
    ("RelotTime", 0x0D, "u16"),
    ("ReuseTime", 0x0F, "u16"),
    ("MissLotAdd", 0x11, "u8"),
    ("IconType", 0x12, "u8"),
    ("IconCol", 0x13, "u8"),
    ("ClearEnemy", 0x14, "s32"),
]
PACKED_SIZE = 0x14 + 4

ICON_IDS = set(range(1, 51)) | {76, 80, 81, 85, 88}
COL_IDS = set(range(0, 17))


def unpack(table, start, off, kind):
    at = start + off
    if kind == "u8":
        return table[at]
    if kind == "u16":
        return struct.unpack_from("<H", table, at)[0]
    if kind == "u32":
        return struct.unpack_from("<I", table, at)[0]
    if kind == "s32":
        return struct.unpack_from("<i", table, at)[0]
    raise AssertionError(kind)


def hexs(blob):
    return " ".join("%02x" % b for b in bytearray(blob))


def main():
    with open(RESIDENT, "rb") as stream:
        blob = stream.read()
    print(f"resident.arc sha256 = {hashlib.sha256(blob).hexdigest()}")
    print(f"resident.arc size   = {len(blob):,}")

    data, _, entries = parse(RESIDENT)
    hit = [e for e in entries if e[0] == ENTRY]
    if len(hit) != 1:
        raise SystemExit(f"expected exactly one {ENTRY}, found {len(hit)}")
    table, how = body(data, hit[0])
    print(f"entry {ENTRY}: {len(table)} bytes, stored={how}")
    print(f"entry sha256 = {hashlib.sha256(table).hexdigest()}")

    if table[:4] != MAGIC:
        raise SystemExit(f"magic mismatch: {hexs(table[:4])}")
    count = struct.unpack_from("<I", table, 4)[0]
    print(f"magic OK {hexs(MAGIC)}, count={count}, "
          f"record_size={(len(table) - 8) // count}, remainder={(len(table) - 8) % count}")
    if len(table) != 8 + count * PACKED_SIZE:
        raise SystemExit("packed record size does not tile the table")

    ids = []
    rows = []
    for i in range(count):
        start = 8 + i * PACKED_SIZE
        rec = {name: unpack(table, start, off, kind) for name, off, kind in FIELDS}
        ids.append(rec["Index"])
        rows.append((i, start, rec))

    print(f"\nIDs: {ids}")
    if ids != list(range(count)):
        print("NOTE: Index column is not 0..n-1; inspecting further")
    dupes = {x for x in ids if ids.count(x) > 1}
    print(f"duplicate Index values: {sorted(dupes) if dupes else 'none'}")

    header = (f"{'i':>2} {'file':>6} {'Index':>5} {'Sort':>4} {'Cost':>5} "
              f"{'Grp':>3} {'Kind':>4} {'LTT':>3} {'Init':>6} {'Relot':>5} {'Reuse':>5} "
              f"{'Miss':>4} {'Icon':>4} {'Col':>3} {'ClearEnemy':>10}")
    print("\n" + header)
    print("-" * len(header))
    for i, start, rec in rows:
        print(f"{i:>2} {start:#06x} {rec['Index']:>5} {rec['SortId']:>4} {rec['SupportGaugeCost']:>5} "
              f"{rec['SupportActGroup']:>3} {rec['SupportKind']:>4} {rec['LotTimeType']:>3} "
              f"{rec['InitLotTime']:>6} {rec['RelotTime']:>5} {rec['ReuseTime']:>5} "
              f"{rec['MissLotAdd']:>4} {rec['IconType']:>4} {rec['IconCol']:>3} {rec['ClearEnemy']:>10}")

    print("\n--- consistency checks under packed layout ---")
    failures = []
    bad_icon = [r["Index"] for _, _, r in rows if r["IconType"] not in ICON_IDS]
    bad_col = [r["Index"] for _, _, r in rows if r["IconCol"] not in COL_IDS]
    if bad_icon:
        failures.append(f"IconType outside known icon table for IDs {bad_icon}")
    if bad_col:
        failures.append(f"IconCol outside 0..16 for IDs {bad_col}")
    enum_ok = all(r["SupportActGroup"] <= 4 for _, _, r in rows)
    if not enum_ok:
        failures.append("SupportActGroup outside 0..4")
    kinds = sorted({r["SupportKind"] for _, _, r in rows})
    ltt = sorted({r["LotTimeType"] for _, _, r in rows})
    grp = sorted({r["SupportActGroup"] for _, _, r in rows})
    print(f"SupportActGroup values seen: {grp}")
    print(f"SupportKind values seen    : {kinds}")
    print(f"LotTimeType values seen    : {ltt}")
    print(f"InitLotTime min/max        : {min(r['InitLotTime'] for _, _, r in rows)}"
          f"/{max(r['InitLotTime'] for _, _, r in rows)}")
    print(f"RelotTime   min/max        : {min(r['RelotTime'] for _, _, r in rows)}"
          f"/{max(r['RelotTime'] for _, _, r in rows)}")
    print(f"ReuseTime   min/max        : {min(r['ReuseTime'] for _, _, r in rows)}"
          f"/{max(r['ReuseTime'] for _, _, r in rows)}")
    print(f"ReuseTime distinct values  : {len({r['ReuseTime'] for _, _, r in rows})}/{count}")
    print(f"ClearEnemy  distinct values: {sorted({r['ClearEnemy'] for _, _, r in rows})}")

    print("\n--- ID 3 record, byte-exact ---")
    start = 8 + 3 * PACKED_SIZE
    raw = table[start:start + PACKED_SIZE]
    print(f"file offset {start:#06x}..{start + PACKED_SIZE - 1:#06x}: {hexs(raw)}")
    for name, off, kind in FIELDS:
        print(f"  +{off:#04x} {name:<18} {kind:<4} = {unpack(table, start, off, kind)}")

    print("\n--- misaligned u16 reads previously mistaken for cooldown ---")
    for off in (0x0C, 0x0E, 0x10, 0x12, 0x14):
        print(f"  +{off:#04x} u16 = {struct.unpack_from('<H', table, start + off)[0]}")

    print("\n--- ReuseTime sanity: relation to other time fields ---")
    reuse_ge_init = all(r["ReuseTime"] >= r["InitLotTime"] for _, _, r in rows)
    print(f"ReuseTime >= InitLotTime for every record: {reuse_ge_init}")
    if not reuse_ge_init:
        for _, _, r in rows:
            if r["ReuseTime"] < r["InitLotTime"]:
                print(f"  ID {r['Index']}: Init={r['InitLotTime']} Reuse={r['ReuseTime']}")

    if failures:
        print("\nFAILED:")
        for line in failures:
            print(" -", line)
        raise SystemExit(1)
    print("\nAll packed-layout consistency checks passed.")


if __name__ == "__main__":
    main()
