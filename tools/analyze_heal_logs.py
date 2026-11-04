#!/usr/bin/env python3
"""Summarise Forge heal logs from the `[heal]` plugin lines.

The heal stream mixes sources that are NOT distinguishable by amount alone
without knowing the setup. Confirmed mapping for these test sessions:

  d=+1    passive regen, about 1 HP per 60 ticks (60 ticks/s)
  d=+4    rare single burst where HP does not move; not a support move
  d=+50   palico support horn (the thing this project is tuning)
  d=+80   the player passively eating a chestnut after HP hit zero
          -> a "went down" marker, NOT a palico heal
  others  unidentified; keep them visible but out of the primary metric

Primary metric: palico heals per minute = events with 20 <= d <= 79.

Usage:
    python analyze_heal_logs.py LABEL=PATH [LABEL=PATH ...]
    python analyze_heal_logs.py --dir DIR
"""

import os
import re
import statistics
import sys

HEAL = re.compile(r"\[heal\] n=(\d+) t=(\d+) dt=(\d+) d=\+(\d+) hp=(\d+)/(\d+) vt=(\S+)")

REGEN = 1
HORN_MIN, HORN_MAX = 20, 79
DOWN_MARK = 80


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
    bins = {}
    for e in events:
        bins.setdefault(e["d"], []).append(e)
    horns = [e for e in events if HORN_MIN <= e["d"] <= HORN_MAX]
    gaps = [(horns[i + 1]["t"] - horns[i]["t"]) / 60.0 for i in range(len(horns) - 1)]
    return {
        "span_s": span_s,
        "minutes": minutes,
        "all": len(events),
        "bins": {k: len(v) for k, v in bins.items()},
        "horns": len(horns),
        "horn_per_min": len(horns) / minutes if minutes else 0.0,
        "gap_median": statistics.median(gaps) if gaps else 0.0,
        "downs": len(bins.get(DOWN_MARK, [])),
        "regen": len(bins.get(REGEN, [])),
    }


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

    header = (f"{'session':<12} {'window':>8} {'horns':>6} {'per-min':>8} "
              f"{'gap_med':>8} {'downs':>6} {'regen':>6}  bins")
    print(header)
    print("-" * (len(header) + 12))
    rows = []
    for label, path in pairs:
        if not os.path.isfile(path):
            print(f"{label:<12} (missing)")
            continue
        m = metrics(load(path))
        if m is None:
            print(f"{label:<12} (no heal events)")
            continue
        rows.append((label, m))
        bins = " ".join(f"+{k}:{v}" for k, v in sorted(m["bins"].items()))
        print(f"{label:<12} {m['span_s']:7.0f}s {m['horns']:6d} "
              f"{m['horn_per_min']:8.2f} {m['gap_median']:8.1f} "
              f"{m['downs']:6d} {m['regen']:6d}  {bins}")

    if len(rows) >= 2:
        base = rows[0]
        b = base[1]["horn_per_min"]
        print(f"\nrelative to {base[0]} ({b:.2f} horn/min):")
        for label, m in rows[1:]:
            ratio = m["horn_per_min"] / b if b else 0.0
            print(f"  {label:<12} {ratio:5.2f}x   horns {base[1]['horns']} -> "
                  f"{m['horns']}, downs {base[1]['downs']} -> {m['downs']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
