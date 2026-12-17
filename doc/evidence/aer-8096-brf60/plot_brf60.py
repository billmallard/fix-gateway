#!/usr/bin/env python3
"""AER-8096 (BRF60): one column per override step, from the probe's own
RREF truth.  python3 plot_brf60.py <truth.jsonl[.gz]> <steps.jsonl> <out.png>"""
import gzip
import json
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

AC, CMD, INK, INK2, SURF, BAND = "#2a78d6", "#eb6834", "#0b0b0b", "#52514e", "#fcfcfb", "#f0efec"
op = gzip.open if sys.argv[1].endswith(".gz") else open
T = [json.loads(l) for l in op(sys.argv[1], "rt")]
S = [json.loads(l) for l in open(sys.argv[2]) if '"step": "live"' not in l]
TITLE = {"gps_dev": "override_gps: CDI held +1.5 dots",
         "gps_crs": "override_gps: course held leg +25",
         "nav_steer": "override_nav_heading: heading 147.5",
         "fd_roll": "override_flightdir_roll: 12 deg, then 0"}
fig, ax = plt.subplots(3, len(S), figsize=(4.2 * len(S), 8.4), sharex=True, facecolor=SURF)
for c, s in enumerate(S):
    t0, t1 = s["t0"], s["t1"]
    end = min([t1 + 30] + [n["t0"] - 1 for n in S[c + 1:]])   # stop before the next step
    rows = [r for r in T if t0 - 5 <= r["t"] <= end]
    x = [r["t"] - t0 for r in rows]
    for a in ax[:, c]:
        a.set_facecolor(SURF)
        a.axvspan(0, t1 - t0, color=BAND, zorder=0)
        a.grid(color="#e4e3df", lw=0.6)
        for sp in ("top", "right"):
            a.spines[sp].set_visible(False)
        a.tick_params(colors=INK2, labelsize=8)
    on = [(r["t"] - t0, r) for r in rows if t0 <= r["t"] <= t1]
    # roll: the aircraft against the flight director's bank command (X-Plane's, or ours in fd_roll)
    ax[0, c].plot(x, [r["fd_roll_ind"] for r in rows], color=CMD, lw=2, ls="--", label="flight director roll")
    ax[0, c].plot(x, [r["roll"] for r in rows], color=AC, lw=2, label="aircraft roll")
    # heading: the aircraft against what was commanded
    ax[1, c].plot(x, [r["hdg_mag"] for r in rows], color=AC, lw=2, label="aircraft heading (mag)")
    if s["step"] in ("gps_crs", "gps_dev"):
        ax[1, c].plot(x, [r["crs"] for r in rows], color=CMD, lw=2, ls="--", label="GPS course (gps_course_degtm)")
    if s["step"] == "nav_steer":
        ax[1, c].plot([p for p, _ in on], [r["steer"] for _, r in on], color=CMD, lw=2, ls="--",
                      label="written nav_steer_deg_mag")
    # CDI: what the HSI shows against what was written
    ax[2, c].plot(x, [r["hsi_hdef"] for r in rows], color=AC, lw=4, label="HSI deflection shown")
    ax[2, c].plot(x, [r["hdef"] for r in rows], color=CMD, lw=1.5, ls="--",
                  label="gps_hdef_dot (written while override_gps is set)")
    ax[0, c].set_title(f"{TITLE[s['step']]}\n{s['result']}", fontsize=9, color=INK)
    ax[2, c].set_xlabel("s from override on (shaded: override set)", fontsize=8, color=INK2)
ax[0, 0].set_ylabel("roll, deg (right +)", fontsize=8, color=INK2)
ax[1, 0].set_ylabel("deg magnetic", fontsize=8, color=INK2)
ax[2, 0].set_ylabel("CDI, dots (course right +)", fontsize=8, color=INK2)
h, l = [], []
for a in ax.flat:
    for hh, ll in zip(*a.get_legend_handles_labels()):
        if ll not in l:
            h.append(hh); l.append(ll)
fig.legend(h, l, fontsize=8, loc="lower center", ncol=3, frameon=False, labelcolor=INK2)
fig.suptitle("X-Plane 12 SR22 G1000, autopilot in NAV on GPS: session 81efd51bce43, V27 HENER-VTU, 2026-12-15",
             fontsize=10, color=INK)
fig.tight_layout(rect=(0, 0.06, 1, 1))
fig.savefig(sys.argv[3], dpi=110, facecolor=SURF)
