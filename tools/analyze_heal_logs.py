#!/usr/bin/env python3
"""Compare the two Forge logs: heal event frequency for 2X vs 4X."""

import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(os.path.dirname(HERE), "猎猫与随从_标定R4b_带治疗日志_20261104")

FILES = [
    ("2X", os.path.join(PKG, "forge-loader—2X.log")),
    ("4X", os.path.join(PKG, "forge-loader--4x.log")),
]

HEAL = re.compile(r"\[heal\] n=(\d+) t=(\d+) dt=(\d+) d=\+(\d+) hp=(\d+)/(\d+) vt=(\S+)")
SA = re.compile(r"\[sa\] .*")


def load(path):
    with open(path, "r", encoding="utf-8", errors="replace") as stream:
        lines = stream.read().splitlines()
    heals = []
    sa = []
    for line in lines:
        hit = HEAL.search(line)
        if hit:
            heals.append({
                "n": int(hit.group(1)),
                "t": int(hit.group(2)),
                "dt": int(hit.group(3)),
                "d": int(hit.group(4)),
                "hp": int(hit.group(5)),
                "max": int(hit.group(6)),
                "vt": hit.group(7),
            })
        elif "[sa]" in line:
            sa.append(line.strip())
    return heals, sa, len(lines)


def summarize(label, heals, sa, total_lines):
    print(f"\n{'=' * 72}\n{label}: log lines={total_lines}, heal events={len(heals)}")
    if not heals:
        return
    first, last = heals[0]["t"], heals[-1]["t"]
    span_s = (last - first) / 60.0
    print(f"  tick window {first}..{last} = {span_s:.1f}s (60 ticks/s)")

    regen = [h for h in heals if h["d"] == 1]
    real = [h for h in heals if h["d"] > 1]
    print(f"  +1 regen ticks: {len(regen)}   (dt median "
          f"{statistics.median([h['dt'] for h in regen]) if regen else '-'})")
    print(f"  heals >1 HP  : {len(real)}")

    if real:
        deltas = sorted(h["d"] for h in real)
        print(f"  heal magnitudes: {deltas}")
        gaps = [real[i + 1]["t"] - real[i]["t"] for i in range(len(real) - 1)]
        if gaps:
            print(f"  gap between heals (ticks): min={min(gaps)} "
                  f"median={statistics.median(gaps):.0f} max={max(gaps)} "
                  f"mean={statistics.mean(gaps):.1f}")
            print(f"  gaps >=60 ticks: {sum(1 for g in gaps if g >= 60)}/{len(gaps)}")
        print(f"  heals per minute (over window): {len(real) / (span_s / 60.0):.2f}")

    if sa:
        print(f"  [sa] lines: {len(sa)}")
        for line in sa[:6]:
            print("    ", line[:120])
        if len(sa) > 6:
            print(f"     ... {len(sa) - 6} more")


def main():
    results = {}
    for label, path in FILES:
        if not os.path.isfile(path):
            print(f"missing: {path}")
            continue
        heals, sa, total = load(path)
        summarize(label, heals, sa, total)
        results[label] = (heals, sa)

    if len(results) == 2 and all(results.values()):
        print(f"\n{'=' * 72}\nside by side")
        for label in ("2X", "4X"):
            heals = results[label][0]
            real = [h for h in heals if h["d"] > 1]
            span = (heals[-1]["t"] - heals[0]["t"]) / 60.0
            print(f"  {label}: window {span:6.1f}s  all={len(heals):4d}  "
                  f">1HP={len(real):3d}  per-min={len(real) / (span / 60.0) if span else 0:5.2f}")


if __name__ == "__main__":
    main()
