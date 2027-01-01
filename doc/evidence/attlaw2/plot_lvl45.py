#!/usr/bin/env python3
"""ATTLAW2: LVL from 45 deg of bank on X-Plane's SR22, dev against this
branch: bank, normal load factor, vertical speed and the pitch command, from
LVL's press.

    python3 plot_lvl45.py d1 b2 lvl45_dev_vs_branch.png
"""
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                         # noqa: E402

from compare import FPM, rows                           # noqa: E402

LABELS = {"d1": "dev (0f49308c)", "b2": "this branch (43a94f85)"}
COLORS = {"d1": "#b0413e", "b2": "#2a6f97"}


def series(run):
    truth = [r for r in rows(run, "truth.jsonl") if "roll" in r]
    t0 = next(r["t"] for r in truth if r.get("step") == "lvl45")
    tr = [r for r in truth if t0 - 1.0 <= r["t"] <= t0 + 15.0]
    bus = [r for r in rows(run, "fix.jsonl") if t0 - 1.0 <= r["t"] <= t0 + 15.0 and r.get("ILPCMD")]
    return t0, tr, bus


def main():
    runs, out = sys.argv[1:-1], sys.argv[-1]
    fig, ax = plt.subplots(4, 1, figsize=(8, 9), sharex=True)
    for run in runs:
        t0, tr, bus = series(run)
        t = [r["t"] - t0 for r in tr]
        kw = dict(color=COLORS.get(run), label=LABELS.get(run, run))
        ax[0].plot(t, [r["roll"] for r in tr], **kw)
        ax[1].plot(t, [r["g_nrml"] for r in tr], **kw)
        ax[2].plot(t, [r["vy_ms"] * FPM for r in tr], **kw)
        ax[3].plot([r["t"] - t0 for r in bus], [float(r["ILPCMD"]) for r in bus], **kw)
        ax[3].plot(t, [r["pitch"] for r in tr], linestyle=":", color=COLORS.get(run))
    ax[0].axhline(30, color="grey", lw=0.8, ls="--")
    ax[1].axhline(1.0, color="grey", lw=0.8, ls="--")
    ax[0].set_ylabel("bank, deg")
    ax[1].set_ylabel("normal g")
    ax[2].set_ylabel("VS, fpm (geometric)")
    ax[3].set_ylabel("pitch, deg\n(solid: ILPCMD,\ndotted: flown)")
    ax[3].set_xlabel("s from LVL pressed")
    ax[0].legend(loc="upper right")
    ax[0].set_title("LVL from 44 deg of bank, -5 deg pitch, -1,400 fpm: X-Plane SR22")
    fig.tight_layout()
    fig.savefig(out, dpi=110)


if __name__ == "__main__":
    main()
