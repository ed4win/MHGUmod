#!/usr/bin/env python3
"""Deeper comparison of the two heal logs.

The raw heal stream mixes several sources:
  d=+1   passive regen (about 1 HP per 60 ticks)
  d=+4   bursts on consecutive ticks, source unknown yet
  d>=20  discrete heals, the only thing that can plausibly be a support horn

This script separates them and groups the small bursts so the two sessions can
be compared on the source that matters.
"""

import os
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(os.path.dirname(HERE), "猎猫与随从_标定R4b_带治疗日志_20261104")

FILES = [
    ("2X", os.path.join(PKG, "forge-loader—2X.log")),
    ("4X", os.path.join(PKG, "forge-loader--4x.log")),
]

HEAL = re.compile(r"\[heal\] n=(\d+) t=(\d+) dt=(\d+) d=\+(\d+) hp=(\d+)/(\d+) vt=(\S+)")
BIG = 20
BURST_GAP = 12


def load(path):
    events = []
    with open(path, "r", encoding="utf-8", errors="replace") as stream:
        for line in stream:
            hit = HEAL.search(line)
            if hit:
                events.append((int(hit.group(2)), int(hit.group(4)), int(hit.group(5))))
    return events


def bursts(events, want):
    """group consecutive events with the given delta, gap <= BURST_GAP ticks"""
    picked = [e for e in events if e[1] == want]
    groups, cur = [], []
    for tick, delta, hp in picked:
        if cur and tick - cur[-1][0] > BURST_GAP:
            groups.append(cur)
            cur = []
        cur.append((tick, delta, hp))
    if cur:
        groups.append(cur)
    return groups


def report(label, events):
    span = (events[-1][0] - events[0][0]) / 60.0
    print(f"\n{'=' * 74}\n{label}  window {span:.0f}s  events {len(events)}")

    big = [e for e in events if e[1] >= BIG]
    print(f"\n  discrete heals (d >= {BIG}): {len(big)}  "
          f"({len(big) / (span / 60.0):.2f}/min)")
    if big:
        ticks = [e[0] for e in big]
        gaps = [(ticks[i + 1] - ticks[i]) / 60.0 for i in range(len(ticks) - 1)]
        print(f"    amounts: {[e[1] for e in big]}")
        print(f"    gaps(s): {[round(g, 1) for g in gaps]}")
        if gaps:
            print(f"    gap median {statistics.median(gaps):.1f}s  "
                  f"min {min(gaps):.1f}s  max {max(gaps):.1f}s")
        print(f"    HP after: {[e[2] for e in big]}")

    four = bursts(events, 4)
    total4 = sum(len(g) for g in four)
    print(f"\n  +4 events: {total4} in {len(four)} bursts")
    for i, group in enumerate(four[:12]):
        start = group[0][0]
        dur = (group[-1][0] - group[0][0]) / 60.0
        print(f"    burst {i}: t={start} len={len(group)} dur={dur:.1f}s "
              f"hp {group[0][2]}->{group[-1][2]}  ticks={[g[0] for g in group][:8]}")
    if len(four) > 12:
        print(f"    ... {len(four) - 12} more bursts")
    if four:
        lens = [len(g) for g in four]
        print(f"    burst length median {statistics.median(lens):.0f} max {max(lens)}")

    others = {}
    for tick, delta, hp in events:
        if delta != 1 and delta != 4:
            others[delta] = others.get(delta, 0) + 1
    print(f"\n  other amounts: {dict(sorted(others.items()))}")


def main():
    data = {}
    for label, path in FILES:
        if not os.path.isfile(path):
            print("missing", path)
            continue
        data[label] = load(path)
        report(label, data[label])

    if len(data) == 2:
        print(f"\n{'=' * 74}\nsummary")
        print(f"  {'log':4} {'window':>8} {'d>=20':>6} {'per-min':>8} {'+4 total':>9} {'+4 bursts':>10}")
        for label in ("2X", "4X"):
            events = data[label]
            span = (events[-1][0] - events[0][0]) / 60.0
            big = [e for e in events if e[1] >= BIG]
            four = bursts(events, 4)
            print(f"  {label:4} {span:7.0f}s {len(big):6d} "
                  f"{len(big) / (span / 60.0):8.2f} "
                  f"{sum(len(g) for g in four):9d} {len(four):10d}")


if __name__ == "__main__":
    main()
