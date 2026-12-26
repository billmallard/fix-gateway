#!/usr/bin/env python3
"""ATTLAW1 against ATTX1, four steps of the same script, each from its
flight's own truth (attprobe.Sim) and bus (fix.jsonl).

    python plot_attlaw1.py ../attx1/flight f2 attlaw1_vs_attx1.png
"""
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                         # noqa: E402

from compare import FPM, Flight                         # noqa: E402

OLD, NEW = "#eb6834", "#2a78d6"     # categorical slots 1 and 2, validated together
INK, MUTED = "#0b0b0b", "#52514e"


def since(f, step, start):
    rs = f.seg(step)
    t0 = start(rs)
    return rs, t0


def panels(f):
    out = {}
    rs, t0 = since(f, "lvl", lambda rs: next(r["t"] for r in rs if r.get("servos", 0) > 0.5))
    out["lvl"] = [(r["t"] - t0, r["vy_ms"] * FPM) for r in rs if r["t"] >= t0 - 1]
    rs = f.seg("climb_500")
    t0 = rs[0]["t"]
    out["climb"] = [(r["t"] - t0, float(r["VS"])) for r in f.bus_between(t0, t0 + 45)]
    rs = f.seg("hdg_right")
    t0 = rs[0]["t"]
    out["bank"] = [(r["t"] - t0, r["roll"]) for r in rs]
    alts = [r for r in f.truth if r.get("step") == "alt"]
    last = [r for r in alts if r["t"] > alts[-1]["t"] - 15.0]
    press = [r for r in f.steps_list if r["step"] == "alt"][-1]["at_press_ft"]
    t0 = last[0]["t"]
    out["alt"] = [(r["t"] - t0, r["alt"] - press) for r in last]
    return out


def main():
    from compare import rows
    a, b = Flight(sys.argv[1]), Flight(sys.argv[2])
    a.steps_list, b.steps_list = rows(sys.argv[1], "steps.jsonl"), rows(sys.argv[2], "steps.jsonl")
    pa, pb = panels(a), panels(b)
    fig, ax = plt.subplots(2, 2, figsize=(11, 7), dpi=110)
    spec = [("lvl", "LVL from a -2,000 fpm dive: vertical speed (truth), fpm", (0, 20), None),
            ("climb", "VS +500, fixed throttle: VS on the bus, fpm", (0, 45), 500),
            ("bank", "HDG, bug 60 deg right: bank, deg (limit 25)", (0, 40), 25),
            ("alt", "ALT pressed at -1,000 fpm: altitude from the press, ft", (0, 15), 0)]
    for axis, (key, title, xlim, ref) in zip(ax.flat, spec):
        for data, colour, style, name in ((pa[key], OLD, "--", "ATTX1, dev's law"),
                                          (pb[key], NEW, "-", "ATTLAW1, this branch")):
            axis.plot([x for x, _ in data], [y for _, y in data], style, color=colour, lw=2, label=name)
        if ref is not None:
            axis.axhline(ref, color=MUTED, lw=0.8, ls=":")
        axis.set_xlim(*xlim)
        axis.set_title(title, fontsize=10, color=INK, loc="left")
        axis.set_xlabel("s", fontsize=9, color=MUTED)
        axis.grid(True, color="#e6e5e0", lw=0.6)
        for s in ("top", "right"):
            axis.spines[s].set_visible(False)
        axis.tick_params(colors=MUTED, labelsize=8)
    ax[0][0].legend(frameon=False, fontsize=9, loc="lower right")
    fig.tight_layout()
    fig.savefig(sys.argv[3])


if __name__ == "__main__":
    main()
