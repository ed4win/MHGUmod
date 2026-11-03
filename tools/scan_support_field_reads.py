#!/usr/bin/env python3
"""Find the code that reads cOtSupportActionBase runtime time fields.

The packed layout is a *file* layout; at runtime the DTI object keeps the
declared offsets, so a consumer reads +0x10 (InitLotTime), +0x12 (RelotTime),
+0x14 (ReuseTime) and +0x16 (MissLotAdd).

This scans the decrypted NSO text for those load instructions and maps each
hit to the containing function in the decompiled main.c index.
"""

import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TEXT = os.path.join(HERE, "_text.bin")
MAIN_C = os.path.join(ROOT, "MHGU反编译-做mod直接喂给ai就行", "main.c")
NSO = os.path.join(ROOT, "MHGU反编译-做mod直接喂给ai就行", "main")
BASE = 0x60000000

RT_NIBBLE = b"".join(bytes([(rt << 4) | 0x1]) for rt in range(16))
RT_NIBBLE0 = b"".join(bytes([rt << 4]) for rt in range(16))
RN_NIBBLE = b"".join(bytes([0xD0 | rn]) for rn in range(16))
RN_NIBBLE_9 = b"".join(bytes([0x90 | rn]) for rn in range(16))

# name -> compiled regex for a 4-byte little-endian ARM load instruction
PATTERNS = {
    "ldrb +0x08": re.compile(b"\x08[" + RT_NIBBLE0 + b"][" + RN_NIBBLE + b"]\xe5"),
    "ldrb +0x09": re.compile(b"\x09[" + RT_NIBBLE0 + b"][" + RN_NIBBLE + b"]\xe5"),
    "ldrb +0x0a": re.compile(b"\x0a[" + RT_NIBBLE0 + b"][" + RN_NIBBLE + b"]\xe5"),
    "ldrb +0x0d": re.compile(b"\x0d[" + RT_NIBBLE0 + b"][" + RN_NIBBLE + b"]\xe5"),
    "ldrh +0x10": re.compile(b"\xb0[" + RT_NIBBLE + b"][" + RN_NIBBLE + b"]\xe1"),
    "ldrh +0x12": re.compile(b"\xb2[" + RT_NIBBLE + b"][" + RN_NIBBLE + b"]\xe1"),
    "ldrh +0x14": re.compile(b"\xb4[" + RT_NIBBLE + b"][" + RN_NIBBLE + b"]\xe1"),
    "ldrb +0x16": re.compile(b"\x16[" + RT_NIBBLE0 + b"][" + RN_NIBBLE + b"]\xe5"),
    "ldr  +0x14": re.compile(b"\x14[" + RT_NIBBLE0 + b"][" + RN_NIBBLE_9 + b"]\xe5"),
    "ldrb +0x18": re.compile(b"\x18[" + RT_NIBBLE0 + b"][" + RN_NIBBLE + b"]\xe5"),
    "ldr  +0x18": re.compile(b"\x18[" + RT_NIBBLE0 + b"][" + RN_NIBBLE_9 + b"]\xe5"),
}

# A cOtSupportActionBase consumer reads these consecutive fields together.
SIGNATURE = ("ldrh +0x10", "ldrh +0x12", "ldrh +0x14")
WINDOW = 512


def load_text():
    if os.path.isfile(TEXT):
        with open(TEXT, "rb") as stream:
            return stream.read()
    sys.path.insert(0, HERE)
    from check_nso_hook import lz4_block_decompress
    with open(NSO, "rb") as stream:
        blob = stream.read()
    offs = [struct.unpack_from("<I", blob, 0x10 + i * 16)[0] for i in range(3)] + [len(blob)]
    text = lz4_block_decompress(blob[offs[0]:offs[1]], struct.unpack_from("<I", blob, 0x18)[0])
    with open(TEXT, "wb") as stream:
        stream.write(text)
    return text


def function_index():
    starts = []
    pattern = re.compile(r"^//----- \(([0-9A-F]{8})\)")
    with open(MAIN_C, "r", encoding="utf-8", errors="replace") as stream:
        for lineno, line in enumerate(stream, 1):
            hit = pattern.match(line)
            if hit:
                starts.append((int(hit.group(1), 16) - BASE, lineno))
    starts.sort()
    return starts


def containing(starts, off):
    lo, hi, best = 0, len(starts) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        if starts[mid][0] <= off:
            best = starts[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def main():
    text = load_text()
    starts = function_index()
    print(f"text {len(text):,} bytes; {len(starts)} functions indexed from main.c\n")

    per_kind = {name: [] for name in PATTERNS}
    for name, pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            off = match.start()
            if off & 3:
                continue
            per_kind[name].append(off)
    print("aligned occurrences:", {k: len(v) for k, v in per_kind.items()})

    # collect per function
    groups = {}
    for name, offsets in per_kind.items():
        for off in offsets:
            func = containing(starts, off)
            if func is None:
                continue
            groups.setdefault(func[0], {"hits": [], "line": func[1]})["hits"].append((off, name))

    # a candidate must read the three consecutive u16 time fields in one window
    candidates = []
    for addr, info in groups.items():
        by_kind = {}
        for off, name in info["hits"]:
            by_kind.setdefault(name, []).append(off)
        if not all(k in by_kind for k in SIGNATURE):
            continue
        best = None
        for a in by_kind["ldrh +0x10"]:
            for b in by_kind["ldrh +0x12"]:
                for c in by_kind["ldrh +0x14"]:
                    span = max(a, b, c) - min(a, b, c)
                    if span <= WINDOW and (best is None or span < best[0]):
                        best = (span, min(a, b, c))
        if best is None:
            continue
        window_lo, window_hi = best[1], best[1] + best[0]
        extra = sorted({name for off, name in info["hits"] if window_lo <= off <= window_hi})
        candidates.append((addr, info["line"], best[0], extra))

    print(f"\nfunctions reading +0x10/+0x12/+0x14 inside {WINDOW} bytes: {len(candidates)}")
    for addr, line, span, extra in sorted(candidates):
        kinds = ", ".join(k for k in extra if k != "ldrh +0x10" or True)
        print(f"  {addr + BASE:08X}  main.c line {line:<8} span {span:>3}B  {kinds}")


if __name__ == "__main__":
    main()
