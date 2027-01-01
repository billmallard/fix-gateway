#  SPDX-License-Identifier: GPL-2.0-or-later
"""Plot a speed-sequence strip (tests/sitl/speed_sequence.py, FGCSPD).

usage: python plot_strip.py <speed_vs.csv> <out.png> "<title>"

Three panels on one time axis: IAS against the minimum speed (the hold
shaded), the vertical speed, and the altitude.
"""
import csv
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def main(src, dst, title):
    rows = list(csv.DictReader(open(src)))
    t0 = num(rows[0]["t"])
    t = [num(r["t"]) - t0 for r in rows]
    fig, ax = plt.subplots(3, 1, figsize=(9, 7), sharex=True, constrained_layout=True)
    ias = [num(r["IAS"]) for r in rows]
    vmin = [num(r["vmin"]) for r in rows]
    ax[0].plot(t, ias, color="#1f4e79", label="IAS")
    ax[0].plot(t, vmin, color="#b03a2e", linestyle="--", label="minimum speed")
    ax[0].plot(t, [None if v is None else v + 5 for v in vmin], color="#d68910",
               linestyle=":", label="caution (minimum + 5 kt)")
    held = [r["hold"] == "min" for r in rows]
    for a in ax:
        a.fill_between(t, 0, 1, where=held, transform=a.get_xaxis_transform(),
                       color="#d5dbdb", alpha=0.6, linewidth=0)
    ax[0].set_ylabel("kt")
    ax[0].legend(loc="upper right", fontsize=8)
    ax[1].plot(t, [num(r["VS"]) for r in rows], color="#1f4e79")
    ax[1].axhline(0, color="#7f8c8d", linewidth=0.8)
    ax[1].set_ylabel("VS, fpm")
    ax[2].plot(t, [num(r["ALT"]) for r in rows], color="#1f4e79")
    ax[2].set_ylabel("ALT, ft")
    ax[2].set_xlabel("s (shaded: the protection holding the minimum speed)")
    ax[0].set_title(title, fontsize=10)
    fig.savefig(dst, dpi=110)


if __name__ == "__main__":
    main(*sys.argv[1:4])
