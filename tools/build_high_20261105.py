#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在“支援封顶60”成品包基础上做 2026-11-05 数值强化版。

变更：
  1) 被动支援槽间隔 pl_w15 +0x27C：160 -> 120
  2) 两份 hitdata：物理 MV ×1.35、属性修正 ×1.20（从原版重算）
  3) w15_support_value：前 4 类事件支援槽 ×1.35（从原版重算）
  4) 8 个防御 float：×2.00 -> ×2.50（在原包 2.00 的基础上）
  5) 愤怒参数：首领 420/150s/+25、战斗 480/140s/+30、防御 450/120s/+25
  6) 野兽持续：pl_w15 +0x3B8 9000 -> 12600
  7) 插件：后空翻结束闪光（外部传入的 NRO）

武器强化保持原版 15/30，不动。
"""
import hashlib
import os
import shutil
import struct
import sys

sys.path.insert(0, r'D:\Tools\MHGUmod\_work')
from arc_tool import parse, body          # noqa: E402
from arc_writer import rebuild, verify    # noqa: E402

ROOT = r'D:\Tools\MHGUmod'
VANILLA_ARC = os.path.join(ROOT, 'MHGU1.4解包', 'nativeNX', 'arc')
BASE = os.path.join(ROOT, '猎猫与随从_成品_支援封顶60_20261104')
OUT = os.path.join(ROOT, '猎猫与随从_成品_支援封顶60_20261105_愤怒野兽_高数值')
NEW_NRO = r'C:\Users\qingl\AppData\Local\mhgu-prowler-sa-build-hi\sa_gp.nro'

W15_REL = os.path.join('player', 'quest', 'w15.arc')
W15M_REL = os.path.join('player', 'quest', 'w15_m.arc')
RES_REL = os.path.join('loc', 'arc', 'resident.arc')
OTO_REL = os.path.join('otomo', 'otomo_quest.arc')
NRO_REL = os.path.join('plugins', 'prowler_sa.nro')

HITDATA = (r'player\hit\pl_we15_slash_hitdata', r'player\hit\pl_we15_strike_hitdata')
PARAM = r'player\param\pl_w15'
SUPPORT = r'player\param\w15_support_value'
ANGRY = r'player\param\w15_angry_param'
RESIDENT_ENTRY = r'otomo\param\airou_resident_param'

MV_PERCENT = 135
ELEMENT_PERCENT = 120
GAUGE_PERCENT = 135
DEFENSE_OLD = 2.00
DEFENSE_NEW = 2.50
DEFENSE_IDX = (14, 15, 16, 17, 18, 19, 20, 25)

ANGRY_TARGETS = {
    0: (420, 9000, 25),   # 首领 150s
    1: (480, 8400, 30),   # 战斗 140s
    2: (450, 7200, 25),   # 防御 120s
}
PL_SET = {0x84: 16.0, 0x27C: 120.0, 0x3B8: 12600.0}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def round_signed_percent(value, percent):
    if value >= 0:
        return (value * percent + 50) // 100
    return -((-value * percent + 50) // 100)


def patch_hitdata(name, original):
    if original[:4] != b'HDP\0' or (len(original) - 0x10) % 0x38:
        raise RuntimeError(f'{name}: 格式异常')
    count = struct.unpack_from('<I', original, 8)[0]
    if count != (len(original) - 0x10) // 0x38:
        raise RuntimeError(f'{name}: 记录数异常')
    patched = bytearray(original)
    for i in range(count):
        start = 0x10 + i * 0x38
        old_mv = struct.unpack_from('<h', original, start + 0x04)[0]
        if old_mv > 0:
            struct.pack_into('<h', patched, start + 0x04,
                             min(32767, round_signed_percent(old_mv, MV_PERCENT)))
        old_elem = struct.unpack_from('<f', original, start + 0x28)[0]
        if 0.0 < old_elem <= 4.0:
            struct.pack_into('<f', patched, start + 0x28, old_elem * ELEMENT_PERCENT / 100.0)
        if patched[start + 0x26:start + 0x28] != original[start + 0x26:start + 0x28]:
            raise AssertionError(f'{name} rec {i}: +0x26 被改')
        if patched[start + 0x2C:start + 0x30] != original[start + 0x2C:start + 0x30]:
            raise AssertionError(f'{name} rec {i}: +0x2C 被改')
    return bytes(patched)


def patch_support(original):
    if len(original) != 8 + 19 * 36:
        raise RuntimeError('w15_support_value 长度异常')
    patched = bytearray(original)
    for i in range(4):
        start = 8 + i * 36
        if struct.unpack_from('<i', original, start)[0] != 0:
            raise RuntimeError(f'攻击槽记录 {i} GaugeGain 非 0')
        for j in range(8):
            off = start + 4 + j * 4
            old = struct.unpack_from('<f', original, off)[0]
            struct.pack_into('<f', patched, off, old * GAUGE_PERCENT / 100.0)
    return bytes(patched)


def patch_param(original):
    b = bytearray(original)
    assert len(b) == 1092
    # 武器强化保持原版
    for off, expect in ((0x1AC, 15.0), (0x1B4, 30.0)):
        got = struct.unpack_from('<f', b, off)[0]
        assert abs(got - expect) < 1e-6, f'0x{off:X} 期望 {expect} 实际 {got}'
    for off, val in PL_SET.items():
        old = struct.unpack_from('<f', b, off)[0]
        print(f'  pl_w15 +0x{off:03X}: {old:g} -> {val:g}')
        struct.pack_into('<f', b, off, val)
    return bytes(b)


def patch_angry(original):
    b = bytearray(original)
    assert len(b) == 144
    ver, cnt = struct.unpack_from('<fI', b, 0)
    assert abs(ver - 6.0) < 1e-6 and cnt == 8
    for i, (req, t, crit) in ANGRY_TARGETS.items():
        base = 8 + i * 17
        print(f'  angry[{i}] {struct.unpack_from("<I", b, base)[0]}/'
              f'{struct.unpack_from("<f", b, base + 4)[0]:g}/'
              f'{struct.unpack_from("<B", b, base + 16)[0]} -> {req}/{t}/{crit}')
        struct.pack_into('<I', b, base, req)
        struct.pack_into('<f', b, base + 4, float(t))
        struct.pack_into('<B', b, base + 16, crit)
    return bytes(b)


def main():
    if os.path.exists(OUT):
        raise SystemExit(f'输出已存在：{OUT}')
    shutil.copytree(BASE, OUT)

    # ---------- w15.arc：从原版重算数值 ----------
    src = os.path.join(VANILLA_ARC, W15_REL)
    dst = os.path.join(OUT, 'romfs', 'nativeNX', 'arc', W15_REL)
    d, _, es = parse(src)
    m = {e[0]: e for e in es}
    repl = {}
    for name in HITDATA:
        repl[name] = patch_hitdata(name, body(d, m[name])[0])
    repl[SUPPORT] = patch_support(body(d, m[SUPPORT])[0])
    print('pl_w15：')
    repl[PARAM] = patch_param(body(d, m[PARAM])[0])
    print('angry：')
    repl[ANGRY] = patch_angry(body(d, m[ANGRY])[0])
    rebuild(src, dst, repl)
    verify(src, dst, repl)
    print(f'w15.arc rebuilt: {os.path.getsize(dst):,} bytes')

    # ---------- resident.arc：2.00 -> 2.50 ----------
    res_src = os.path.join(BASE, 'romfs', 'nativeNX', RES_REL)
    res_dst = os.path.join(OUT, 'romfs', 'nativeNX', RES_REL)
    rd, _, res_es = parse(res_src)
    rm = {e[0]: e for e in res_es}
    raw = body(rd, rm[RESIDENT_ENTRY])[0]
    if len(raw) != 0x24 + 26 * 4:
        raise RuntimeError(f'airou_resident_param 长度异常 {len(raw)}')
    rb = bytearray(raw)
    for idx in DEFENSE_IDX:
        off = 0x24 + idx * 4
        old = struct.unpack_from('<f', rb, off)[0]
        # 底包是 2.00 倍，换回原值再乘 2.50
        base_val = old / DEFENSE_OLD
        new = base_val * DEFENSE_NEW
        struct.pack_into('<f', rb, off, new)
        print(f'  def[{idx}] {old:.4f} -> {new:.4f}')
    new_res = bytes(rb)
    rebuild(res_src, res_dst, {RESIDENT_ENTRY: new_res})
    verify(res_src, res_dst, {RESIDENT_ENTRY: new_res})

    # ---------- 插件 ----------
    shutil.copyfile(NEW_NRO, os.path.join(OUT, 'romfs', 'nativeNX', NRO_REL))

    # ---------- 汇编报告 ----------
    lines = [
        'MHGU 猎猫与随从 20261105 愤怒野兽 高数值版',
        '底包：猎猫与随从_成品_支援封顶60_20261104',
        '',
        '相对底包的改动：',
        '  1) pl_w15 +0x27C 被动支援槽间隔 160 -> 120',
        '  2) hitdata 物理 MV ×1.35、属性修正 ×1.20（从原版重算）',
        '  3) w15_support_value 前 4 类事件 ×1.35（从原版重算）',
        '  4) resident 8 个防御 float ×2.00 -> ×2.50',
        '  5) 愤怒：首领 420/9000/+25、战斗 480/8400/+30、防御 450/7200/+25',
        '  6) 野兽持续 pl_w15 +0x3B8 9000 -> 12600（210s）',
        '  7) 插件：后空翻结束 MHFX 闪光，尾窗 24 帧不变',
        '',
        'w15.arc sha256 ' + sha256_file(dst),
        'resident.arc sha256 ' + sha256_file(res_dst),
        'prowler_sa.nro sha256 ' + sha256_file(os.path.join(OUT, 'romfs', 'nativeNX', NRO_REL)),
    ]
    with open(os.path.join(OUT, '本次改动说明.md'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
