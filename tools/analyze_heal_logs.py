#!/usr/bin/env python3
"""Summarise Forge heal logs from `[heal]` plugin lines.

The raw stream mixes several sources, so only discrete heals are a usable
metric:

  d=+1    passive regen, about 1 HP per 60 ticks (60 ticks/s)
  d=+4    rare single burst where HP does not move; not a support move
  d>=20   discrete heals, the only thing that can be a palico horn

Usage:
    python analyze_heal_logs.py LABEL=PATH [LABEL=PATH ...]
    python analyze_heal_logs.py --dir DIR        # every *.log in DIR
"""

import os
import re
import statistics
import sys
from collections import Counter

HEAL = re.compile(r"\[heal\] n=(\d+) t=(\d+) dt=(\d+) d=\+(\d+) hp=(\d+)/(\d+) vt=(\S+)")
DISCRETE = 20


def load(path):
    events = []
    with open(path, "r", encoding="utf-8", errors="replace") as stream:
        for line in stream:
            hit = HEAL.search(line)
            if hit:
                events.append({
                    "t": int(hit.group(2)),
                    "d": int(hit.group(4)),
                    "hp": int(hit.group(5)),
                    "max": int(hit.group(6)),
                })
    return events


def metrics(events):
    if not events:
        return None
    span_s = (events[-1]["t"] - events[0]["t"]) / 60.0
    minutes = span_s / 60.0
    discrete = [e for e in events if e["d"] >= DISCRETE]
    amounts = Counter(e["d"] for e in discrete)
    gaps = [(discrete[i + 1]["t"] - discrete[i]["t"]) / 60.0
            for i in range(len(discrete) - 1)]
    regen = [e for e in events if e["d"] == 1]
    return {
        "span_s": span_s,
        "all": len(events),
        "discrete": len(discrete),
        "per_min": len(discrete) / minutes if minutes else 0.0,
        "gap_median": statistics.median(gaps) if gaps else 0.0,
        "amounts": amounts,
        "regen": len(regen),
        "steps": [e for e in events if e["d"] == 4],
    }


def row(label, m):
    if m is None:
        return f"{label:<10} (no heal events)"
    amounts = " ".join(f"+{k}:{v}" for k, v in sorted(m["amounts"].items())) or "-"
    return (f"{label:<10} {m['span_s']:7.0f}s {m['all']:6d} {m['discrete']:6d} "
            f"{m['per_min']:7.2f} {m['gap_median']:8.1f} {len(m['steps']):6d}  {amounts}")


def main(argv):
    pairs = []
    if argv and argv[0] == "--dir":
        directory = argv[1]
        for name in sorted(os.listdir(directory)):
            if name.lower().endswith(".log"):
                pairs.append((os.path.splitext(name)[0], os.path.join(directory, name)))
    else:
        for arg in argv:
            label, _, path = arg.partition("=")
            pairs.append((label or os.path.basename(path), path))
    if not pairs:
        print(__doc__)
        return 1

    header = (f"{'session':<10} {'window':>8} {'heals':>6} {'d>=20':>6} "
              f"{'per-min':>7} {'gap_med':>8} {'+4':>6}  amounts")
    print(header)
    print("-" * len(header))
    rows = []
    for label, path in pairs:
        if not os.path.isfile(path):
            print(f"{label:<10} (missing: {path})")
            continue
        m = metrics(load(path))
        rows.append((label, m))
        print(row(label, m))

    usable = [(l, m) for l, m in rows if m]
    if len(usable) >= 2:
        base = usable[0]
        print(f"\nrelative to {base[0]} ({base[1]['per_min']:.2f}/min):")
        for label, m in usable[1:]:
            ratio = m["per_min"] / base[1]["per_min"] if base[1]["per_min"] else 0
            print(f"  {label:<10} {ratio:5.2f}x   (+80: "
                  f"{base[1]['amounts'].get(80, 0)} -> {m['amounts'].get(80, 0)})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
