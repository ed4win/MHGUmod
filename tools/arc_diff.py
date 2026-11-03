#!/usr/bin/env python3
"""Independent diff of two ARC files: which entries differ, and where.

Used to confirm a build touched only the entries it claims to touch, without
relying on the build script's own assertions.
"""

import hashlib
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from arc_tool import body, parse  # noqa: E402


def diff(src, out, limit=24):
    sd, _, se = parse(src)
    od, _, oe = parse(out)
    sm, om = {e[0]: e for e in se}, {e[0]: e for e in oe}
    print(f"src {src}\n  sha256 {hashlib.sha256(open(src, 'rb').read()).hexdigest()} entries={len(se)}")
    print(f"out {out}\n  sha256 {hashlib.sha256(open(out, 'rb').read()).hexdigest()} entries={len(oe)}")
    if list(sm) != list(om):
        print("ENTRY LIST CHANGED")
        return 1
    changed = 0
    for name in sm:
        a = body(sd, sm[name])[0]
        b = body(od, om[name])[0]
        if a == b:
            continue
        changed += 1
        if len(a) != len(b):
            print(f"  {name}: length {len(a)} -> {len(b)}")
            continue
        offsets = [i for i in range(len(a)) if a[i] != b[i]]
        chunks = []
        start = prev = offsets[0]
        for o in offsets[1:]:
            if o == prev + 1:
                prev = o
                continue
            chunks.append((start, prev))
            start = prev = o
        chunks.append((start, prev))
        print(f"  {name}: {len(offsets)} byte(s) differ in {len(chunks)} run(s)")
        for lo, hi in chunks[:limit]:
            print(f"     {lo:#06x}..{hi:#06x}  {a[lo:hi + 1].hex()} -> {b[lo:hi + 1].hex()}")
        if len(chunks) > limit:
            print(f"     ... {len(chunks) - limit} more run(s)")
    print(f"entries with differences: {changed}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: arc_diff.py <source.arc> <output.arc>")
    sys.exit(diff(sys.argv[1], sys.argv[2]))
