"""Strips of the first BRF58 recording: X-Plane's OBS course and CDI against
the engine's, through VTU.  From the repo root:

    PYTHONPATH=src:. python3 doc/evidence/aer-7864-brf58/plot_brf58.py

Writes brf58_obs_strips.png beside this file.  The engine is flown by the
replay in tests/sim/test_brf58_obs_xplane_replay.py.
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from tests.sim import test_brf58_obs_xplane_replay as rp  # noqa: E402

XP, ENG = "#eb6834", "#2a78d6"     # categorical slots 2 and 1 (validated pair)
INK, MUTED, GRID = "#1f1f1e", "#6b6a63", "#e6e5df"

samples, events = rp.fly(rp.load("obs"))
t = [s["t"] for s in samples]
obs = rp.in_obs(samples)
t_on, t_off = obs[0]["t"], obs[-1]["t"]
near = [s["t"] for s in obs if s["wp_dis"] <= rp.XPB025_NM]
t_from = next(s["t"] for s in rp.settled(samples) if s["tf"] == rp.TF_FROM)

fig, axes = plt.subplots(3, 1, figsize=(11, 8), sharex=True, gridspec_kw={"height_ratios": [3, 3, 2]})
panels = [
    ("Course, deg magnetic", [("X-Plane EXTCRS", "ext_crs", XP), ("Engine FPLCRS", "crs", ENG)]),
    ("CDI, fraction of full scale", [("X-Plane EXTCDI", "ext_cdi", XP), ("Engine FPLCDI", "cdi", ENG)]),
    ("CDI, engine minus X-Plane", [("difference", None, INK)]),
]
for ax, (title, series), where in zip(axes, panels, ["center right", "lower right", None]):
    ax.axvspan(t_on, t_off, color="#f1f0ea", zorder=0)
    ax.axvspan(min(near), max(near), color="#dcdbd3", zorder=0)
    for label, key, colour in series:
        y = [s["cdi"] - s["ext_cdi"] for s in samples] if key is None else [s[key] for s in samples]
        ax.plot(t, y, color=colour, lw=2 if key != "crs" and key != "cdi" else 1.4, label=label)
    ax.set_ylabel(title, color=MUTED, fontsize=9)
    ax.grid(True, color=GRID, lw=0.6)
    ax.tick_params(colors=MUTED, labelsize=8)
    for sp in ax.spines.values():
        sp.set_visible(False)
    if len(series) > 1:
        ax.legend(loc=where, frameon=False, fontsize=9)
axes[0].set_ylim(125, 262)
axes[2].set_ylim(-0.03, 0.03)
for x, text, y in [(t_on, "OBS on (softkey 5), course 256", 258), (t_from, "FROM past VTU", 244),
                   (t_off, "OBS off: the engine goes on to EXERT", 230)]:
    for ax in axes:
        ax.axvline(x, color=MUTED, lw=0.8, ls=":")
    left = x == t_on
    axes[0].annotate(text, (x, y), xytext=(4 if left else -4, 0), ha="left" if left else "right",
                     textcoords="offset points", fontsize=8, color=INK, va="top")
axes[0].annotate("within 0.25 nm of VTU (XPB-025)", (max(near), 136), xytext=(6, 0), textcoords="offset points",
                 fontsize=8, color=INK)
axes[2].set_xlabel("seconds from the start of the trace (session 36d6643c5de4, 5 Hz)", color=MUTED, fontsize=9)
fig.suptitle("X-Plane's G1000 in OBS through VTU, against the engine replayed on the same positions",
             color=INK, fontsize=11, x=0.01, ha="left")
fig.tight_layout()
out = Path(__file__).resolve().parent / "brf58_obs_strips.png"
fig.savefig(out, dpi=110, facecolor="#fcfcfb")
print(out)
