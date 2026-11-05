#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""猎猫愤怒参数补丁：只替换 w15.arc 里的 player\\param\\w15_angry_param 一个条目。

用法：
    python patch_angry.py <原版 w15.arc> [输出 w15.arc] [选项]

选项：
    --scheme recommended   推荐方案（默认）
    --scheme conservative  保守回退方案
    --time-only            只改持续时间，阈值/会心/槽倍率一律保持原版
    --dry-run              只打印修改前后，不写文件

示例：
    python patch_angry.py "D:\\...\\w15.arc" out\\w15.arc
    python patch_angry.py "D:\\...\\w15.arc" --dry-run
    python patch_angry.py "D:\\...\\w15.arc" out\\w15.arc --time-only

记录布局（144 B = 8 B 头 + 8 条 x 17 B）：
    +0  u32  mRequirePoint            愤怒阈值
    +4  f32  mAngryTime               愤怒持续（1/60 秒）
    +8  f32  mAddPointTime            随时间充能（原版 60，本方案不动）
    +12 f32  mAttackSupportGaugeBias  愤怒中攻击获得的支援槽倍率
    +16 u8   mAddCritical             愤怒中会心 +N
"""
import argparse
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, '..', '_work')
sys.path.insert(0, os.path.abspath(WORK))

from arc_tool import parse, body          # noqa: E402
from arc_writer import rebuild, verify    # noqa: E402

ENTRY = r'player\param\w15_angry_param'
PL_ENTRY = r'player\param\pl_w15'
BEAST_OFF = 0x3B8          # pl_w15：野兽持续（1/60 秒）
HDR = 8
STRIDE = 17
COUNT = 8

# 记录顺序（0-based）。依据：会心 20/15/10 与爆弹 75 秒的特征和 wiki 吻合。
RECORDS = {
    '首领': 0,
    '战斗': 1,
    '防御': 2,
    '辅助': 3,
    '治疗': 4,
    '爆弹': 5,
    '采集': 6,
    '野兽': 7,
}

# 方案 A：推荐。四只重点猫小幅上调，其余四只保持原版作对照。
RECOMMENDED = {
    '战斗': {'req': 540, 'time': 7200, 'gauge': 1.10, 'crit': 25},
    '防御': {'req': 450, 'time': 6000, 'gauge': 1.25, 'crit': 20},
    '野兽': {'req': 500, 'time': 6000, 'gauge': 1.30, 'crit': 15},
    '首领': {'req': 540, 'time': 6000, 'gauge': 1.20, 'crit': 15},
}

# 方案 B：保守。只动时长和阈值，会心/槽倍率保持原版。
CONSERVATIVE = {
    '战斗': {'req': 570, 'time': 6900},
    '防御': {'req': 475, 'time': 5700},
    '野兽': {'req': 525, 'time': 5700},
    '首领': {'req': 570, 'time': 5700},
}

# 第一轮实机测试值（2026-11-04）：三只上调，野兽保持原版做对照。
ROUND1 = {
    '首领': {'req': 420, 'time': 9000, 'crit': 25},   # 150s
    '战斗': {'req': 480, 'time': 8400, 'crit': 30},   # 140s
    '防御': {'req': 450, 'time': 7200, 'crit': 25},   # 120s
}

# --time-only：只改持续时间，其余字段一律不碰。
TIME_ONLY = {
    '战斗': {'time': 7200},
    '防御': {'time': 6000},
    '野兽': {'time': 6000},
    '首领': {'time': 6000},
}


def fix_console_encoding():
    """统一按 UTF-8 输出；cmd 里请先 chcp 65001，pwsh 7 / Windows Terminal 默认即可。"""
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass


def read_records(raw):
    """返回 {猫名: dict(req, time, add, gauge, crit)}。"""
    out = {}
    for name, i in RECORDS.items():
        base = HDR + i * STRIDE
        out[name] = {
            'req': struct.unpack_from('<I', raw, base)[0],
            'time': struct.unpack_from('<f', raw, base + 4)[0],
            'add': struct.unpack_from('<f', raw, base + 8)[0],
            'gauge': struct.unpack_from('<f', raw, base + 12)[0],
            'crit': struct.unpack_from('<B', raw, base + 16)[0],
        }
    return out


def check_layout(raw):
    if len(raw) != HDR + COUNT * STRIDE:
        raise SystemExit(f'长度不符：{len(raw)}，应为 {HDR + COUNT * STRIDE}')
    ver, cnt = struct.unpack_from('<fI', raw, 0)
    if abs(ver - 6.0) > 1e-6 or cnt != COUNT:
        raise SystemExit(f'头部不符：version={ver} count={cnt}')


def apply_patch(raw, targets):
    b = bytearray(raw)
    for name, fields in targets.items():
        i = RECORDS[name]
        base = HDR + i * STRIDE
        if 'req' in fields:
            req = int(fields['req'])
            if not 1 <= req <= 0xFFFFFFFF:
                raise SystemExit(f'{name}: req 越界 {req}')
            struct.pack_into('<I', b, base, req)
        if 'time' in fields:
            t = float(fields['time'])
            if not 1.0 <= t <= 131070.0:
                raise SystemExit(f'{name}: time 越界 {t}')
            struct.pack_into('<f', b, base + 4, t)
        if 'gauge' in fields:
            g = float(fields['gauge'])
            if not 1.0 <= g <= 3.0:
                raise SystemExit(f'{name}: gauge 越界 {g}')
            struct.pack_into('<f', b, base + 12, g)
        if 'crit' in fields:
            c = int(fields['crit'])
            if not 0 <= c <= 100:
                raise SystemExit(f'{name}: crit 越界 {c}')
            struct.pack_into('<B', b, base + 16, c)
    return bytes(b)


def fmt(rec):
    return (f"阈值 {rec['req']:>3}  时长 {rec['time']:>6.0f} ({rec['time']/60:>5.1f}s)  "
            f"槽 x{rec['gauge']:.2f}  会心 +{rec['crit']:<3}  充能 {rec['add']:.0f}")


def main():
    ap = argparse.ArgumentParser(description='修改猎猫愤怒参数（w15_angry_param）')
    ap.add_argument('src', help='原版 w15.arc')
    ap.add_argument('out', nargs='?', help='输出 w15.arc；dry-run 时可省略')
    ap.add_argument('--scheme', choices=['recommended', 'conservative', 'round1'],
                    default='recommended')
    ap.add_argument('--time-only', action='store_true', help='只改持续时间')
    ap.add_argument('--beast-duration', type=float, metavar='秒',
                    help='同时改野兽持续（例如 210），写 pl_w15 +0x3B8')
    ap.add_argument('--dry-run', action='store_true', help='只打印，不写文件')
    args = ap.parse_args()
    fix_console_encoding()

    if args.time_only:
        targets = TIME_ONLY
        label = '只改持续时间'
    elif args.scheme == 'conservative':
        targets = CONSERVATIVE
        label = '保守方案（只改阈值+时长）'
    elif args.scheme == 'round1':
        targets = ROUND1
        label = '第一轮实机测试值'
    else:
        targets = RECOMMENDED
        label = '推荐方案'

    d, _, es = parse(args.src)
    entry = next((e for e in es if e[0] == ENTRY), None)
    if entry is None:
        raise SystemExit(f'{args.src} 里没有 {ENTRY}')
    raw, _ = body(d, entry)
    check_layout(raw)

    before = read_records(raw)
    print(f'== {ENTRY}  当前值 ==')
    for name in RECORDS:
        print(f'  {name:<3} {fmt(before[name])}')

    print(f'\n== 应用：{label} ==')
    for name, fields in targets.items():
        print(f'  {name:<3} ' + ', '.join(f'{k}={v}' for k, v in fields.items()))

    new = apply_patch(raw, targets)
    after = read_records(new)
    print('\n== 修改后 ==')
    for name in RECORDS:
        mark = '*' if name in targets else ' '
        print(f'{mark} {name:<3} {fmt(after[name])}')

    # 自检：未列出的字段必须与修改前一致
    for name in RECORDS:
        for k in ('req', 'time', 'add', 'gauge', 'crit'):
            if k not in targets.get(name, {}) and before[name][k] != after[name][k]:
                raise SystemExit(f'自检失败：{name} 的 {k} 被意外改动')

    repl = {ENTRY: new}
    beast_sec = None
    if args.beast_duration is not None:
        beast_sec = float(args.beast_duration)
        if not 1.0 <= beast_sec <= 2184.0:
            raise SystemExit(f'野兽时长越界：{beast_sec}')
        pl_e = next((e for e in es if e[0] == PL_ENTRY), None)
        if pl_e is None:
            raise SystemExit(f'{args.src} 里没有 {PL_ENTRY}')
        pl_raw, _ = body(d, pl_e)
        if len(pl_raw) != 1092:
            raise SystemExit(f'pl_w15 长度不符：{len(pl_raw)}')
        old_b = struct.unpack_from('<f', pl_raw, BEAST_OFF)[0]
        new_b = beast_sec * 60.0
        pb = bytearray(pl_raw)
        struct.pack_into('<f', pb, BEAST_OFF, new_b)
        repl[PL_ENTRY] = bytes(pb)
        print('\n== 野兽持续 ==')
        print(f'  pl_w15 +0x{BEAST_OFF:03X}  {old_b:.0f} ({old_b/60:.1f}s) -> {new_b:.0f} ({beast_sec:.1f}s)')

    if args.dry_run:
        print('\n[dry-run] 未写文件')
        return

    if not args.out:
        raise SystemExit('需要输出路径，或加 --dry-run')

    n, size = rebuild(args.src, args.out, repl)
    verify(args.src, args.out, repl)

    d2, _, es2 = parse(args.out)
    m2 = {e[0]: e for e in es2}
    raw2, _ = body(d2, m2[ENTRY])
    if raw2 != new:
        raise SystemExit('回读校验失败：w15_angry_param')
    if beast_sec is not None:
        pl2, _ = body(d2, m2[PL_ENTRY])
        got = struct.unpack_from('<f', pl2, BEAST_OFF)[0]
        if abs(got - beast_sec * 60.0) > 1e-3:
            raise SystemExit('回读校验失败：pl_w15 野兽持续')
    print(f'\nOK -> {args.out}  ({n} entries, {size:,} bytes, 已回读校验)')


if __name__ == '__main__':
    main()
