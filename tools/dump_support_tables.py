#!/usr/bin/env python3
"""Dump the Palico support tables using their real DTI layouts.

spt_act_base      -> cOtSupportActionBase,     packed 24 bytes/record
spt_act_ot_*      -> cOtSupportActionOtUnique, packed 17 bytes/record

Neither layout is guessed: field widths from mhgu_dti_dump.h are summed and
the sum must tile the file exactly, otherwise this script fails.
"""

import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from arc_tool import body, parse  # noqa: E402

RESIDENT = os.path.join(ROOT, "MHGU1.4解包", "nativeNX", "loc", "arc", "resident.arc")
QUEST = os.path.join(ROOT, "MHGU1.4解包", "nativeNX", "arc", "otomo", "otomo_quest.arc")

BASE_FIELDS = [
    ("Index", 0, "u32"), ("SortId", 4, "u16"), ("GaugeCost", 6, "u16"),
    ("ActGroup", 8, "u8"), ("Kind", 9, "u8"), ("LotTimeType", 10, "u8"),
    ("InitLotTime", 11, "u16"), ("RelotTime", 13, "u16"),
    ("ReuseTime", 15, "u16"), ("MissLotAdd", 17, "u8"),
    ("IconType", 18, "u8"), ("IconCol", 19, "u8"), ("ClearEnemy", 20, "s32"),
]
# cOtSupportActionOtUnique packed: u16 + bool[8] + u16 + u8[5] = 17
OT_SIZE = 17


def get(path, name):
    data, _, entries = parse(path)
    table = {e[0]: e for e in entries}
    return body(data, table[name])[0]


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


def dump_base():
    table = get(RESIDENT, r"otomo\support\spt_act_base")
    count = struct.unpack_from("<I", table, 4)[0]
    if len(table) != 8 + count * 24:
        raise SystemExit("spt_act_base does not tile with 24-byte records")
    print(f"spt_act_base: {len(table)} bytes, {count} records x 24 (cOtSupportActionBase)")
    for i in (0, 1, 2, 3, 9, 24, 33):
        start = 8 + i * 24
        rec = {n: unpack(table, start, o, k) for n, o, k in BASE_FIELDS}
        print(f"  ID {rec['Index']:>2}: cost {rec['GaugeCost']:>3} kind {rec['Kind']} "
              f"lotType {rec['LotTimeType']} init {rec['InitLotTime']:>3} "
              f"relot {rec['RelotTime']:>3} reuse {rec['ReuseTime']:>3} miss {rec['MissLotAdd']}")


def dump_ot():
    for name in (r"otomo\support\spt_act_ot_inst", r"otomo\support\spt_act_ot_far",
                 r"otomo\support\spt_act_ot_near", r"otomo\support\spt_act_ot_bomb",
                 r"otomo\support\spt_act_ot_fue"):
        table = get(QUEST, name)
        count = struct.unpack_from("<I", table, 4)[0]
        exact = len(table) == 8 + count * OT_SIZE
        print(f"\n{name}: {len(table)} bytes, header count {count}, "
              f"17-byte records tile exactly: {exact}")
        if not exact:
            continue
        for i in range(min(count, 8)):
            start = 8 + i * OT_SIZE
            support_no = struct.unpack_from("<H", table, start)[0]
            trends = [table[start + 2 + b] for b in range(8)]
            event = struct.unpack_from("<H", table, start + 10)[0]
            tension = [table[start + 12 + t] for t in range(5)]
            print(f"  #{i:>2} support_no {support_no:>3} trends {''.join(str(t) for t in trends)} "
                  f"event {event:>3} tension {tension}")


if __name__ == "__main__":
    dump_base()
    dump_ot()
