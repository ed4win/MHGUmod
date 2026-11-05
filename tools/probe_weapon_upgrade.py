#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探测包：把 pl_w15 里两个可疑字段改成 MHX 的 +20 / +50，用来实机确认
它们是不是「武器强化」的攻击/会心加成。

    +0x1AC  15.0 -> 20.0
    +0x1B4  30.0 -> 50.0

只改这两个 float，其余条目原样重打包。确认方法见 README 第 12.2 节。
用法：
    python probe_weapon_upgrade.py <原版 w15.arc> <输出 w15.arc>
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '_work')))

from arc_tool import parse, body          # noqa: E402
from arc_writer import rebuild, verify    # noqa: E402

ENTRY = r'player\param\pl_w15'
SIZE = 1092
PATCHES = [(0x1AC, 15.0, 20.0), (0x1B4, 30.0, 50.0)]


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__.strip())
    src, out = sys.argv[1], sys.argv[2]

    d, _, es = parse(src)
    e = next((x for x in es if x[0] == ENTRY), None)
    if e is None:
        raise SystemExit(f'{src} 里没有 {ENTRY}')
    raw, _ = body(d, e)
    if len(raw) != SIZE:
        raise SystemExit(f'pl_w15 长度不符：{len(raw)}')

    b = bytearray(raw)
    for off, old_expect, new in PATCHES:
        old = struct.unpack_from('<f', b, off)[0]
        if abs(old - old_expect) > 1e-6:
            raise SystemExit(f'+0x{off:03X} 期望 {old_expect}，实际 {old}')
        struct.pack_into('<f', b, off, new)
        print(f'pl_w15 +0x{off:03X}: {old:g} -> {new:g}')

    new_raw = bytes(b)
    n, size = rebuild(src, out, {ENTRY: new_raw})
    verify(src, out, {ENTRY: new_raw})

    d2, _, es2 = parse(out)
    e2 = next(x for x in es2 if x[0] == ENTRY)
    got, _ = body(d2, e2)
    if got != new_raw:
        raise SystemExit('回读校验失败')
    print(f'OK -> {out}  ({n} entries, {size:,} bytes, 已回读校验)')
    print('用途：进任务用一次武器强化，看攻击加成是否变成 +20、会心是否变成 +50%。')


if __name__ == '__main__':
    main()
