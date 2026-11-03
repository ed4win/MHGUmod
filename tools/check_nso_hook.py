#!/usr/bin/env python3
"""Check the plugin hook site against the local NSO dump (file-level, not runtime).

The local dump's header size fields are inconsistent, but the segment file
offsets are sequential, so segment boundaries can be derived from them and each
segment LZ4 block decoded independently.
"""

import hashlib
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NSO = os.path.join(ROOT, "MHGU反编译-做mod直接喂给ai就行", "main")

HOOK_OFF = 0x002EE508
CHANGE_ACTION_OFF = 0x002AB670
PR_VTABLE_OFF = 0x017515EC
EXPECT_HOOK = 0xE92D4FF0


def lz4_block_decompress(src, expected):
    out = bytearray()
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        out += src[i:i + lit]
        i += lit
        if i >= n:
            break
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            raise ValueError(f"bad match offset {offset} at out {len(out)}")
        mlen = token & 0x0F
        if mlen == 15:
            while True:
                b = src[i]
                i += 1
                mlen += b
                if b != 255:
                    break
        mlen += 4
        start = len(out) - offset
        for k in range(mlen):
            out.append(out[start + k])
    if expected is not None and len(out) != expected:
        raise ValueError(f"decoded {len(out)} bytes, expected {expected}")
    return bytes(out)


def main():
    with open(NSO, "rb") as stream:
        blob = stream.read()
    print(f"nso sha256 = {hashlib.sha256(blob).hexdigest()}")
    print(f"nso size   = {len(blob):,}")
    if blob[:4] != b"NSO0":
        raise SystemExit("not NSO0")

    offs = []
    for i in range(3):
        offs.append(struct.unpack_from("<I", blob, 0x10 + i * 16)[0])
    offs.append(len(blob))
    names = ("text", "rodata", "data")
    segments = {}
    for i, name in enumerate(names):
        raw = blob[offs[i]:offs[i + 1]]
        decomp = struct.unpack_from("<I", blob, 0x10 + i * 16 + 8)[0]
        mem_off = struct.unpack_from("<I", blob, 0x10 + i * 16 + 4)[0]
        try:
            data = lz4_block_decompress(raw, decomp)
            status = f"decoded {len(data):,}"
        except Exception as exc:  # noqa: BLE001
            data = raw
            status = f"DECODE FAILED ({exc}); storing raw {len(raw):,}"
        print(f"{name:<6} file {offs[i]:#010x}..{offs[i + 1]:#010x} "
              f"({len(raw):,} bytes) mem {mem_off:#x} header_decomp {decomp:,}: {status}")
        segments[name] = data

    text = segments["text"]
    print(f"\ntext decoded length = {len(text):,}")
    word = struct.unpack_from("<I", text, HOOK_OFF)[0]
    print(f"main+{HOOK_OFF:#x} = {word:#010x}  expect {EXPECT_HOOK:#010x}  "
          f"-> {'MATCH' if word == EXPECT_HOOK else 'MISMATCH'}")
    print(f"  bytes: {' '.join('%02x' % b for b in text[HOOK_OFF:HOOK_OFF + 16])}")
    ca = struct.unpack_from("<I", text, CHANGE_ACTION_OFF)[0]
    print(f"main+{CHANGE_ACTION_OFF:#x} = {ca:#010x} "
          f"({'(push {r4-r11,lr})' if ca == EXPECT_HOOK else ''})")

    # The prowler vtable lives in the data segment; report what it holds.
    data_seg = segments["data"]
    data_mem = struct.unpack_from("<I", blob, 0x10 + 2 * 16 + 4)[0]
    rel = PR_VTABLE_OFF - data_mem
    if 0 <= rel <= len(data_seg) - 4:
        print(f"data[{PR_VTABLE_OFF:#x}] first entry = "
              f"{struct.unpack_from('<I', data_seg, rel)[0]:#010x}")
    else:
        print(f"prowler vtable {PR_VTABLE_OFF:#x} outside decoded data segment "
              f"(mem range {data_mem:#x}..{data_mem + len(data_seg):#x})")

    sys.exit(0 if word == EXPECT_HOOK else 2)


if __name__ == "__main__":
    main()
