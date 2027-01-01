#!/usr/bin/env python3
"""ATTPROBE1 figures.  plot_attprobe.py flight1/truth.jsonl.gz attprobe1_flight1.png"""
import gzip
import json
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

VS = 196.850394
rows = [json.loads(l) for l in gzip.open(sys.argv[1], "rt") if l.strip()]
t0 = rows[0]["t"]


def sel(steps):
    return [r for r in rows if r.get("step") in steps]


def shade(ax, rs):
    last, start = None, None
    for r in rs + [{"phase": None, "t": rs[-1]["t"]}]:
        if r.get("phase") != last:
            if last is not None:
                ax.axvline(r["t"] - t0, color="0.8", lw=0.8)
                ax.text((start + r["t"]) / 2 - t0, ax.get_ylim()[1], str(last), ha="center", va="top", fontsize=7,
                        color="0.35")
            last, start = r.get("phase"), r["t"]


have = {r.get("step") for r in rows}
panels = [p for p in (("fd_alt", "pitch"), ("fd_both", "both"), ("vs_loop", "vs"), ("loss", "pitch"),
                      ("servo2", "servo"), ("yoke_fd", "yoke")) if p[0] in have]
fig, axes = plt.subplots(len(panels), 1, figsize=(11, 3.1 * len(panels)))
axes = [axes] if len(panels) == 1 else list(axes)
for ax, (step, kind) in zip(axes, panels):
    rs = sel({step})
    t = [r["t"] - t0 for r in rs]
    if kind in ("pitch", "both", "yoke"):
        ax.plot(t, [r["pitch"] for r in rs], color="#1C68A8", label="pitch flown")
        ax.plot(t, [r.get("fd_p_cmd", float("nan")) for r in rs], color="#B4491A", ls="--", label="pitch commanded")
        ax.set_ylabel("deg")
    if kind == "both":
        ax.plot(t, [r["roll"] for r in rs], color="#0F1C2E", label="bank flown")
        ax.plot(t, [r.get("fd_r_cmd", float("nan")) for r in rs], color="#888", ls="--", label="bank commanded")
    if kind == "yoke":
        a2 = ax.twinx()
        a2.plot(t, [r["trim"] for r in rs], color="#3A7D44", label="elevator trim")
        a2.plot(t, [r["yoke_p"] for r in rs], color="#888", ls=":", label="yoke written")
        a2.set_ylabel("ratio")
        a2.legend(loc="lower right", fontsize=7)
    if kind == "vs":
        ax.plot(t, [r["vy_ms"] * VS for r in rs], color="#1C68A8", label="vertical speed flown")
        ax.plot(t, [r.get("vs_cmd", float("nan")) for r in rs], color="#B4491A", ls="--", label="commanded")
        ax.set_ylabel("fpm")
        a2 = ax.twinx()
        a2.plot(t, [r["ias"] for r in rs], color="#3A7D44", lw=0.9, label="IAS (throttle fixed)")
        a2.set_ylabel("KIAS")
        a2.legend(loc="lower right", fontsize=7)
    if kind == "servo":
        ax.plot(t, [r["pitch"] for r in rs], color="#1C68A8", label="pitch flown")
        ax.plot(t, [r.get("pitch_cmd", float("nan")) for r in rs], color="#B4491A", ls="--", label="pitch commanded")
        ax.set_ylabel("deg")
        a2 = ax.twinx()
        a2.plot(t, [r["servo_p"] for r in rs], color="#3A7D44", lw=0.9, label="servo_pitch_ratio")
        a2.plot(t, [r["yoke_p"] for r in rs], color="#888", ls=":", label="yoke written")
        a2.plot(t, [r["total_p"] for r in rs], color="#0F1C2E", lw=0.7, label="total_pitch_ratio")
        a2.set_ylabel("ratio")
        a2.legend(loc="lower right", fontsize=7)
    ax.set_title(step, loc="left", fontsize=10)
    ax.legend(loc="lower left", fontsize=7)
    ax.grid(alpha=0.25)
    shade(ax, rs)
axes[-1].set_xlabel("seconds from the first sample")
fig.tight_layout()
fig.savefig(sys.argv[2], dpi=110)
