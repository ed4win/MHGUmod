#!/usr/bin/env python3
"""Audit the delivered package: what exactly differs from vanilla, entry by entry."""

import os
import struct
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from arc_tool import body, parse  # noqa: E402

PKG = os.path.join(ROOT, "猎猫与随从_成品_支援封顶60_20261104")
VANILLA = os.path.join(ROOT, "MHGU1.4解包")
SUPPORT_IDS = [1, 2, 3, 4, 5, 6, 7, 8, 15, 22, 24, 31, 32, 33, 41, 42, 43, 45, 48, 55]

ARCS = [
    ("romfs/nativeNX/arc/player/quest/w15.arc", "nativeNX/arc/player/quest/w15.arc"),
    ("romfs/nativeNX/arc/player/quest/w15_m.arc", "nativeNX/arc/player/quest/w15_m.arc"),
    ("romfs/nativeNX/loc/arc/resident.arc", "nativeNX/loc/arc/resident.arc"),
    ("romfs/nativeNX/arc/otomo/otomo_quest.arc", "nativeNX/arc/otomo/otomo_quest.arc"),
]


def diff_arc(rel, vanilla_rel):
    out_path = os.path.join(PKG, rel.replace("/", os.sep))
    van_path = os.path.join(VANILLA, vanilla_rel.replace("/", os.sep))
    od, _, oe = parse(out_path)
    vd, _, ve = parse(van_path)
    om = {e[0]: e for e in oe}
    vm = {e[0]: e for e in ve}
    same_names = list(vm) == list(om)
    changed = []
    for name in vm:
        a, b = body(vd, vm[name])[0], body(od, om[name])[0]
        if a != b:
            changed.append((name, a, b))
    print(f"\n{rel}")
    print(f"  entries {len(oe)} (vanilla {len(ve)}), same order: {same_names}")
    print(f"  changed entries: {len(changed)}")
    return changed


def nth(desc):
    print(f"\n  {desc}")


def main():
    print("=" * 78)
    print("ARC 差异审计")
    print("=" * 78)

    # ---- w15.arc
    changed = diff_arc(*ARCS[0])
    for name, a, b in changed:
        n = sum(1 for i in range(min(len(a), len(b))) if a[i] != b[i])
        print(f"    {name}  len={len(a)}  differing bytes={n}")
        if "hitdata" in name:
            mv = set()
            el = set()
            for r in range((len(a) - 0x10) // 0x38):
                s = 0x10 + r * 0x38
                old, new = struct.unpack_from("<h", a, s + 4)[0], struct.unpack_from("<h", b, s + 4)[0]
                if old != new:
                    mv.add((old, new))
                oe_ = struct.unpack_from("<f", a, s + 0x28)[0]
                ne = struct.unpack_from("<f", b, s + 0x28)[0]
                if oe_ != ne:
                    el.add((round(oe_, 3), round(ne, 3)))
            print(f"      MV 改动组合 {len(mv)} 种，元素倍率改动组合 {len(el)} 种")
            print(f"      元素示例: {sorted(el)[:5]}")
        if name.endswith("pl_w15"):
            for off, label in ((0x84, "缩地速度"), (0x27C, "被动支援槽间隔")):
                o = struct.unpack_from("<f", a, off)[0]
                n = struct.unpack_from("<f", b, off)[0]
                print(f"      +{off:#05x} {label}: {o} -> {n}")
        if name.endswith("w15_support_value"):
            print(f"      19 条记录中改动的记录数见字节差异；只应前 4 条倍率")

    # ---- w15_m.arc
    changed = diff_arc(*ARCS[1])
    for name, a, b in changed:
        offs = [i for i in range(len(a)) if a[i] != b[i]]
        print(f"    {name}  differs at {[hex(o) for o in offs]}")
        if len(offs) == 2:
            print(f"      u16 @0x1FE: {struct.unpack_from('<H', a, 0x1FE)[0]}"
                  f" -> {struct.unpack_from('<H', b, 0x1FE)[0]}")

    # ---- resident.arc
    changed = diff_arc(*ARCS[2])
    for name, a, b in changed:
        print(f"    {name}")
        if name.endswith("airou_resident_param"):
            vals = []
            for i in (14, 15, 16, 17, 18, 19, 20, 25):
                o = struct.unpack_from("<f", a, 0x24 + i * 4)[0]
                n = struct.unpack_from("<f", b, 0x24 + i * 4)[0]
                vals.append(f"{i}:{o:.2f}->{n:.2f}")
            print(f"      防御 float: {' '.join(vals)}")
        if name.endswith("spt_act_base"):
            print("      ID  init          relot         reuse")
            for ident in SUPPORT_IDS:
                start = 8 + ident * 24
                old = (struct.unpack_from("<H", a, start + 0x0B)[0],
                       struct.unpack_from("<H", a, start + 0x0D)[0],
                       struct.unpack_from("<H", a, start + 0x0F)[0])
                new = (struct.unpack_from("<H", b, start + 0x0B)[0],
                       struct.unpack_from("<H", b, start + 0x0D)[0],
                       struct.unpack_from("<H", b, start + 0x0F)[0])
                mark = "" if old == new else "  改动"
                print(f"      {ident:>2}  {old[0]:>3}->{new[0]:<3}   {old[1]:>3}->{new[1]:<3}   "
                      f"{old[2]:>3}->{new[2]:<3}{mark}")
            # confirm nothing outside the target records moved
            other = 0
            for i in range(58):
                s = 8 + i * 24
                ident = struct.unpack_from("<I", a, s)[0]
                if ident in SUPPORT_IDS:
                    continue
                if a[s:s + 24] != b[s:s + 24]:
                    other += 1
            print(f"      非目标记录被改动数: {other}")

    # ---- otomo_quest.arc
    changed = diff_arc(*ARCS[3])
    if not changed:
        print("    与原版逐字节相同（未改装）")

    # ---- plugin presence
    nro = os.path.join(PKG, "romfs/nativeNX/plugins/prowler_sa.nro")
    with open(nro, "rb") as stream:
        blob = stream.read()
    print("\n" + "=" * 78)
    print("插件产物")
    print("=" * 78)
    print(f"  size {len(blob):,} bytes")
    for tag, needle in (("治疗日志字符串 [heal]", b"[heal]"),
                        ("攻击 hook 签名 e92d4ff0", bytes.fromhex("f04f2de9")),
                        ("HP hook 签名 e92d48f0", bytes.fromhex("f0482de9")),
                        ("MHFX 符号", b"mhfx")):
        print(f"  {tag}: {'有' if needle in blob else '无'}")


if __name__ == "__main__":
    main()
