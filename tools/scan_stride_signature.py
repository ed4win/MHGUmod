#!/usr/bin/env python3
"""Locate the Palico support-AI decision code by its struct-stride signature.

cOtSupportActionOtUnique records are 17 bytes. Code that walks that array must
compute `base + i * 17`, and 17 = 1 + 16, so the compiler almost always emits

    add rD, rN, rN, lsl #4      (rD = rN * 17)

This script finds those instructions (plus the 24-byte stride used by
cOtSupportActionBase: 24 = 8 + 16, `add rD, rN, rN, lsl #3` after a doubling)
and maps each hit to the containing function in the decompiled main.c index.
"""

import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TEXT = os.path.join(HERE, "_text.bin")
MAIN_C = os.path.join(ROOT, "MHGU反编译-做mod直接喂给ai就行", "main.c")
BASE = 0x60000000


def load_text():
    with open(TEXT, "rb") as stream:
        return stream.read()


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


def is_add_self_shifted(word, shift):
    """add rD, rN, rN, lsl #shift  (rn == rm, LSL, S=0)"""
    if (word & 0xFFF00FF0) != 0xE0800000 | (shift << 7):
        return False
    rn = (word >> 16) & 0xF
    rm = word & 0xF
    return rn == rm


def main():
    text = load_text()
    starts = function_index()
    words = struct.unpack_from("<%dI" % (len(text) // 4), text, 0)

    for shift, label, stride in ((4, "mul17", 17), (3, "mul8plus16", 24)):
        hits = {}
        total = 0
        for i, word in enumerate(words):
            if not is_add_self_shifted(word, shift):
                continue
            total += 1
            off = i * 4
            func = containing(starts, off)
            if func is None:
                continue
            hits.setdefault(func[0], [func[1], 0])[1] += 1
        print(f"\n== {label}: {total} `add rD,rN,rN,lsl #{shift}` instructions "
              f"in {len(hits)} functions")
        for addr in sorted(hits, key=lambda a: -hits[a][1])[:15]:
            line, count = hits[addr]
            print(f"   {addr + BASE:08X}  main.c line {line:<8} count {count}")


if __name__ == "__main__":
    main()
