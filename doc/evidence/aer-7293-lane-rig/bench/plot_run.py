#!/usr/bin/env python3
"""Plot one lane-rig run: the judged key on both lanes against truth, and
lane 2 minus lane 1 against the scripted deviation.

    python3 plot_run.py RUN_DIR KEY CHANNEL OUT.png

Reads RUN/events.csv, truth.csv, clock.json and scenario.yaml.  Bad or old
samples of lane 2 are drawn as hollow markers; a shaded band is each fault's
window.  Needs matplotlib (not a fix-gateway dependency).
"""
import csv
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import yaml  # noqa: E402

run, key, channel, out = sys.argv[1:5]
LANE = {1: "#2a78d6", 2: "#eb6834"}  # categorical slots 1 and 2, validated pair
TRUTH = "#6b6a63"
INK, MUTED, GRID = "#1a1a19", "#6b6a63", "#e4e3dc"

wall0 = json.load(open(os.path.join(run, "clock.json")))["wall0"]
sc = yaml.safe_load(open(os.path.join(run, "scenario.yaml")))
protos = {int(n): lane["protocol"] for n, lane in sc["lanes"].items()}

lanes = {1: [], 2: []}
for r in csv.DictReader(open(os.path.join(run, "events.csv"))):
    if r["wall"] == "wall" or r["key"] != key:
        continue
    try:
        lanes[int(r["lane"])].append((float(r["wall"]) - wall0, float(r["value"]), r["flags"]))
    except ValueError:
        continue
truth = [(float(r["t"]), float(r["truth_" + channel]))
         for r in csv.DictReader(open(os.path.join(run, "truth.csv")))
         if r["lane"] == "1" and r["truth_" + channel] != ""]
t_end = float(sc["duration"])


def keep(rows):
    return [x for x in rows if 0 <= x[0] <= t_end]


fig, (top, bot) = plt.subplots(2, 1, figsize=(10, 6.4), sharex=True,
                               gridspec_kw={"height_ratios": [3, 2]})
for ax in (top, bot):
    for f in sc.get("faults") or []:
        ax.axvspan(f.get("start", 0), f.get("end") or t_end, color="#f1efe8", zorder=0)
    ax.grid(color=GRID, linewidth=0.8)
    ax.tick_params(colors=MUTED)
    for s in ax.spines.values():
        s.set_visible(False)

tt = keep(truth)
top.plot([x[0] for x in tt], [x[1] for x in tt], color=TRUTH, linewidth=1.2,
         linestyle=(0, (4, 3)), label="truth ({})".format(channel))
for n in (1, 2):
    rows = keep(lanes[n])
    top.plot([x[0] for x in rows], [x[1] for x in rows], color=LANE[n], linewidth=2,
             label="lane {} {} ({})".format(n, key, protos[n]))
    flagged = [x for x in rows if x[2].strip("0")]
    if flagged:
        top.scatter([x[0] for x in flagged], [x[1] for x in flagged], s=36,
                    facecolors="none", edgecolors=LANE[n], linewidths=1.2,
                    label="lane {} flagged bad/old".format(n), zorder=3)
top.set_ylabel(key, color=INK)
top.legend(frameon=False, fontsize=9, loc="upper left", labelcolor=INK)
top.set_title("{}: {} on two lanes, faults shaded".format(sc["name"], key),
              color=INK, loc="left", fontsize=11)

# Lane 2 minus lane 1 at each lane-2 sample, against the scripted deviation.
l1 = keep(lanes[1])
diff = []
j = 0
for t, v, _f in keep(lanes[2]):
    while j + 1 < len(l1) and l1[j + 1][0] <= t:
        j += 1
    if l1 and l1[j][0] <= t:
        diff.append((t, v - l1[j][1]))
bot.plot([x[0] for x in diff], [x[1] for x in diff], color=LANE[2], linewidth=2,
         label="lane 2 - lane 1")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "src"))
from fixgw.tools.lanesim.faults import FaultSet  # noqa: E402

ch_faults = [f for f in sc.get("faults") or [] if f.get("channel") == channel
             and f["type"] in ("drift", "bias")]
if ch_faults:
    fs = {n: FaultSet([{k: v for k, v in f.items() if k != "lane"} for f in ch_faults
                       if int(f["lane"]) == n]) for n in (1, 2)}
    ts = [i / 10 for i in range(int(t_end * 10) + 1)]
    bot.plot(ts, [fs[2].expected_deviation(channel, t) - fs[1].expected_deviation(channel, t)
                  for t in ts], color=TRUTH, linewidth=1.2, linestyle=(0, (4, 3)),
             label="scripted")
bot.set_ylabel("difference", color=INK)
bot.set_xlabel("run time, s", color=INK)
bot.legend(frameon=False, fontsize=9, loc="upper left", labelcolor=INK)
fig.tight_layout()
fig.savefig(out, dpi=110, facecolor="#fcfcfb")
print(out)
