"""plot_strip.py -- ATTWDOG1 strip (AER-9097): the flight director override,
X-Plane's servos and the attitude around each case's signal, from a run's
strip.csv (X-Plane's own datarefs at 10 Hz).

  python3 plot_strip.py live-run1 attw_strip.png
"""
import csv
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RUN, OUT = sys.argv[1], sys.argv[2]
BLUE, ORANGE = "#2a78d6", "#eb6834"          # categorical slots 1 and 2 (validated)
INK, INK2, GRID, SURFACE = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
CASES = [
    ("A", "A: crossfill off, SIGKILL\n(no heartbeat: both stay on)"),
    ("B", "B: crossfill on, SIGSTOP\n(link open, silent)"),
    ("C", "C: crossfill on, SIGKILL\n(link dropped)"),
]
PRE, POST = 10.0, 15.0

rows = list(csv.DictReader(open(os.path.join(RUN, "strip.csv"))))
# the session record carries Windows paths: their backslashes are not JSON escapes
session = json.loads(open(os.path.join(RUN, "session.json")).read().replace(chr(92), "/")).get("id", "?")


def f(r, k):
    try:
        return float(r[k])
    except (TypeError, ValueError):
        return None


def held(r):
    return any((f(r, k) or 0) > 0.5 for k in ("ov", "ov_ptch", "ov_roll", "servos"))


def last_line_before(case, t_sig):
    """The gateway's last line to the plugin before the signal (raw log)."""
    path = os.path.join(RUN, "raw-%s.jsonl" % case)
    if not os.path.exists(path):
        return None
    out = [json.loads(line) for line in open(path)]
    ts = [r["t"] for r in out if r["dir"] == "out" and r["t"] < t_sig]
    return ts[-1] if ts else None


plt.rcParams.update({"font.size": 10, "text.color": INK, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.edgecolor": GRID})
fig, ax = plt.subplots(2, 3, figsize=(15, 6.4), sharex=True, sharey="row", facecolor=SURFACE)
for col, (case, title) in enumerate(CASES):
    sig = [r for r in rows if r["case"] == case and r["event"].startswith("SIG")][0]
    t0 = float(sig["t"])
    win = [r for r in rows if t0 - PRE <= float(r["t"]) <= t0 + POST and r["case"] == case]
    t = [float(r["t"]) - t0 for r in win]
    ax[0][col].step(t, [f(r, "ov") for r in win], where="post", color=BLUE, lw=2,
                    label="override_flightdir")
    # servos drawn a hair low so the two steps stay apart where they coincide
    ax[0][col].step(t, [None if f(r, "servos") is None else f(r, "servos") - 0.04 for r in win],
                    where="post", color=ORANGE, lw=2, ls=(0, (4, 3)), label="servos_on")
    ax[1][col].plot(t, [f(r, "roll") for r in win], color=BLUE, lw=2, label="roll")
    ax[1][col].plot(t, [f(r, "pitch") for r in win], color=ORANGE, lw=2, ls=(0, (4, 3)), label="pitch")
    ax[0][col].set_title(title, fontsize=11, loc="left", color=INK)
    clear = next((float(r["t"]) - t0 for r in win if float(r["t"]) > t0 and not held(r)), None)
    note = ("override and servos off at +%.2f s" % clear if clear is not None
            else "both still on at +%.0f s" % POST)
    last = last_line_before(case, t0)
    if last is not None:
        note += "\nlast line from the gateway: %.2f s before" % (t0 - last)
    ax[0][col].text(0.98, 0.5, note, transform=ax[0][col].transAxes, ha="right", va="center",
                    fontsize=9, color=INK2)
    for r in range(2):
        a = ax[r][col]
        a.set_facecolor(SURFACE)
        a.axvline(0, color=INK2, lw=1, ls=":")
        a.grid(True, color=GRID, lw=0.8)
        for s in ("top", "right"):
            a.spines[s].set_visible(False)
    ax[1][col].set_xlabel("s from the signal")
ax[0][0].set_ylabel("on (1) / off (0)")
ax[0][0].set_yticks([0, 1])
ax[0][0].set_ylim(-0.15, 1.25)
ax[1][0].set_ylabel("deg (command: pitch 3, bank 12)")
# in case A's empty lower area: nothing there after the signal
ax[0][0].legend(loc="lower right", bbox_to_anchor=(0.98, 0.12), fontsize=8.5, frameon=False)
ax[1][0].legend(loc="lower right", fontsize=8.5, frameon=False)
fig.suptitle("ATTWDOG1 on X-Plane 12, xplane-fpl-bridge 0.3.0, session %s (2026-12-26): "
             "a gateway flying X-Plane's servos dies three ways" % session,
             x=0.01, ha="left", fontsize=12, color=INK)
fig.tight_layout(rect=(0, 0, 1, 0.95))
fig.savefig(OUT, dpi=110, facecolor=SURFACE)
print("wrote", OUT)
