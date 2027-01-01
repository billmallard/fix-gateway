#!/usr/bin/env python3
"""ATTSIM1 figure: the model flown open loop on X-Plane's recorded commands.

    python3 plot_replay.py out.png

For each recording, the pitch and bank X-Plane was told (``fd_p``, ``fd_r``)
go into ``tests/sr22_model.py``'s ``Airframe`` from the recorded state, with
nothing closing the loop. What comes out is the airframe alone: its pitch
and bank against X-Plane's, its rate against X-Plane's geometric rate, its
IAS against X-Plane's. Prints each panel's error.
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fit import ATTX1, PROBE, load, replay  # noqa: E402

FLIGHTS = (
    ("ATTX1: the guidance computer's law", ATTX1,
     ("lvl", "alt", "descend_500", "descend_500_hold", "climb_500", "climb_500_hold",
      "hdg_right", "hdg_left", "descend_1000")),
    ("ATTPROBE1: the probe's vertical speed loop", PROBE, ("vs_loop",)),
)


def main(out):
    fig, axes = plt.subplots(4, 2, figsize=(14, 10), sharex="col")
    for col, (title, path, steps) in enumerate(FLIGHTS):
        rows = [r for r in load(path) if r.get("step") in steps and r.get("servos") == 1.0]
        a = replay(rows)
        t = a[:, 0]
        panels = ((1, 2, "pitch, deg"), (3, 4, "IAS, kt"), (5, 6, "rate, fpm"))
        for i, (m, x, label) in enumerate(panels):
            ax = axes[i][col]
            ax.plot(t, a[:, x], color="#4a4a4a", lw=1.2, label="X-Plane")
            ax.plot(t, a[:, m], color="#c0392b", lw=1.0, label="model")
            ax.set_ylabel(label)
            ax.grid(alpha=0.3)
            err = a[:, m] - a[:, x]
            print("%-45s %-10s rms %.2f, worst %.2f" % (title, label, np.sqrt(np.mean(err ** 2)),
                                                        np.max(np.abs(err))))
        ax = axes[3][col]
        ax.plot(t, a[:, 9], color="#4a4a4a", lw=1.2, label="X-Plane")
        ax.plot(t, a[:, 8], color="#c0392b", lw=1.0, label="model")
        err = a[:, 8] - a[:, 9]
        print("%-45s %-10s rms %.2f, worst %.2f" % (title, "bank, deg", np.sqrt(np.mean(err ** 2)),
                                                    np.max(np.abs(err))))
        ax.set_ylabel("bank, deg")
        ax.set_xlabel("s from the first engaged sample")
        ax.grid(alpha=0.3)
        axes[0][col].set_title(title)
        axes[0][col].legend(loc="upper right")
    fig.suptitle("The model on X-Plane's recorded pitch and bank commands, open loop")
    fig.tight_layout()
    fig.savefig(out, dpi=90)


if __name__ == "__main__":
    main(sys.argv[1])
