#!/usr/bin/env python3
"""ILOOP4: the two sides' bank against the command they fly, one session.

    python plot.py l4        # writes l4/bank.png

From the truth (``truth.jsonl``, 20 Hz) and each side's bus (5 Hz): the
command is ``ILROLL`` for ArduPlane (its nav_roll) and ``ILRCMD`` for our
core (the guidance computer's bank). Each row starts at the side's engage.
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt         # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze                          # noqa: E402

STEPS = ("turn_right_60", "turn_left_90", "turn_right_90", "reversal", "reversal_back",
         "lvl_turn", "lvl_turn_lvl", "nav", "nav_leg2", "nav_leg3")


def main():
    run = sys.argv[1]
    fig, axes = plt.subplots(2, 1, figsize=(13, 7), sharey=True)
    for ax, (tag, name, title, key) in zip(axes, analyze.SIDES):
        s = analyze.Side(run, tag, name, key)
        seg = s.seg(*STEPS)
        if not seg:
            ax.set_title(title + ": not flown")
            continue
        t0 = seg[0]["t"]
        ax.plot([r["t"] - t0 for r in seg], [r["roll"] for r in seg], lw=1.2, label="bank (X-Plane)")
        cmd = [(r["t"] - t0, analyze.num(r.get(key))) for r in s.between(seg[0]["t"], seg[-1]["t"])]
        ax.plot([t for t, c in cmd if c is not None], [c for t, c in cmd if c is not None],
                lw=1.0, ls="--", label=key)
        last = None
        for r in seg:
            st = r["step"].split(":", 1)[1]
            if st != last and st in ("turn_right_60", "turn_left_90", "turn_right_90", "reversal",
                                     "lvl_turn", "nav"):
                ax.axvline(r["t"] - t0, color="0.8", lw=0.8)
                ax.text(r["t"] - t0 + 2, 22, st.replace("_", " "), fontsize=8, color="0.35")
            last = st
        ax.set_title(title)
        ax.set_ylabel("bank, deg")
        ax.grid(alpha=0.3)
        ax.legend(loc="lower right", fontsize=8)
    axes[-1].set_xlabel("s from the first turn")
    fig.tight_layout()
    fig.savefig(os.path.join(run, "bank.png"), dpi=110)


if __name__ == "__main__":
    main()
