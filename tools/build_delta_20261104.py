#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在“支援封顶60”成品包基础上，叠加本次 1/2/3 三项改动。

1) 愤怒参数（w15_angry_param）：首领 420/150s/+25、战斗 480/140s/+30、防御 450/120s/+25，
   野兽保持包内原值不动。
2) 武器强化还原 MHX（pl_w15 +0x1AC 15->20、+0x1B4 30->50）。
3) 野兽持续 150s -> 210s（pl_w15 +0x3B8 9000->12600）。

只改 w15.arc 的这两个条目，其余 ARC/插件/文档原样复制。
"""
import hashlib
import os
import shutil
import struct
import sys

sys.path.insert(0, r'D:\Tools\MHGUmod\_work')
from arc_tool import parse, body          # noqa: E402
from arc_writer import rebuild, verify    # noqa: E402

BASE = r'D:\Tools\MHGUmod\猎猫与随从_成品_支援封顶60_20261104'
OUT = r'D:\Tools\MHGUmod\猎猫与随从_成品_支援封顶60_20261104_愤怒与武器强化'
W15_REL = r'romfs\nativeNX\arc\player\quest\w15.arc'

ANGRY = r'player\param\w15_angry_param'
PL = r'player\param\pl_w15'

# 记录序号：0 首领 / 1 战斗 / 2 防御 / 7 野兽（野兽本次不动）
ANGRY_TARGETS = {
    0: {'req': 420, 'time': 9000, 'crit': 25},
    1: {'req': 480, 'time': 8400, 'crit': 30},
    2: {'req': 450, 'time': 7200, 'crit': 25},
}
PL_TARGETS = {0x1AC: 20.0, 0x1B4: 50.0, 0x3B8: 12600.0}
# 保留包内已有的两处改动，作为断言
PL_KEEP = {0x84: 16.0, 0x27C: 160.0}


def patch_angry(raw):
    b = bytearray(raw)
    assert len(b) == 144, len(b)
    ver, cnt = struct.unpack_from('<fI', b, 0)
    assert abs(ver - 6.0) < 1e-6 and cnt == 8, (ver, cnt)
    for i, f in ANGRY_TARGETS.items():
        base = 8 + i * 17
        old = (struct.unpack_from('<I', b, base)[0],
               struct.unpack_from('<f', b, base + 4)[0],
               struct.unpack_from('<B', b, base + 16)[0])
        print(f'  angry[{i}] {old} -> ({f["req"]}, {f["time"]}, {f["crit"]})')
        struct.pack_into('<I', b, base, f['req'])
        struct.pack_into('<f', b, base + 4, float(f['time']))
        struct.pack_into('<B', b, base + 16, f['crit'])
    return bytes(b)


def patch_pl(raw):
    b = bytearray(raw)
    assert len(b) == 1092, len(b)
    for off, expect in PL_KEEP.items():
        got = struct.unpack_from('<f', b, off)[0]
        assert abs(got - expect) < 1e-6, f'0x{off:X} 期望保留 {expect}，实际 {got}'
    for off, new in PL_TARGETS.items():
        old = struct.unpack_from('<f', b, off)[0]
        print(f'  pl_w15 +0x{off:03X}: {old:g} -> {new:g}')
        struct.pack_into('<f', b, off, new)
    return bytes(b)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    if os.path.exists(OUT):
        raise SystemExit(f'输出已存在，先移走：{OUT}')
    print('复制成品包 ...')
    shutil.copytree(BASE, OUT)

    src = os.path.join(BASE, W15_REL)
    dst = os.path.join(OUT, W15_REL)
    d, _, es = parse(src)
    m = {e[0]: e for e in es}
    angry_raw, _ = body(d, m[ANGRY])
    pl_raw, _ = body(d, m[PL])

    print('修改愤怒参数：')
    new_angry = patch_angry(angry_raw)
    print('修改 pl_w15：')
    new_pl = patch_pl(pl_raw)

    repl = {ANGRY: new_angry, PL: new_pl}
    n, size = rebuild(src, dst, repl)
    verify(src, dst, repl)
    print(f'重建 {dst}：{n} 条目，{size:,} 字节')

    # 对比：相对成品包只应有 2 个条目变化
    d2, _, es2 = parse(dst)
    m2 = {e[0]: e for e in es2}
    changed = []
    for name in m:
        a, _ = body(d, m[name])
        b, _ = body(d2, m2[name])
        if a != b:
            changed.append(name)
    print('相对成品包改动条目：', changed)
    assert sorted(changed) == sorted([ANGRY, PL]), changed

    # 校验：未改动的条目必须逐字节一致
    print('w15.arc sha256:', sha256(dst))


if __name__ == '__main__':
    main()
