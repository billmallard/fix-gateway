"""AER-8045 FUELC3: FUELUSED against X-Plane's own fuel burned, session 044f09f649b4.
Input: fuel_bus.csv (the bench logger, 1 s). Output: fuelused_vs_xplane.png."""
import csv
from datetime import datetime
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

rows = [r for r in csv.DictReader(open("fuel_bus.csv"))
        if r["FUELCMDACK"] == "1" and r["FUELQT_flags"] == "" and r["FUELF1_flags"] == ""]
t0 = datetime.fromisoformat(rows[0]["utc"].replace("Z", "+00:00"))
q0 = float(rows[0]["FUELQT"]) + float(rows[0]["FUELUSED"])   # X-Plane's fuel at TANKS
m = [(datetime.fromisoformat(r["utc"].replace("Z", "+00:00")) - t0).total_seconds() / 60 for r in rows]
used = [float(r["FUELUSED"]) for r in rows]
xp = [q0 - float(r["FUELQT"]) for r in rows]
diff = [float(r["FUELDIFF"]) for r in rows]

SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE = "#2a78d6", "#eb6834"
plt.rcParams.update({"font.size": 11, "axes.edgecolor": INK2, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK2})
fig, (a, b) = plt.subplots(2, 1, figsize=(9, 6.4), dpi=150, sharex=True,
                           gridspec_kw={"height_ratios": [2, 1]}, facecolor=SURF)
for ax in (a, b):
    ax.set_facecolor(SURF)
    ax.grid(True, color=GRID, linewidth=0.8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
a.plot(m, xp, color=ORANGE, linewidth=2, label="X-Plane fuel burned (fuel on board at TANKS minus now)")
a.plot(m, used, color=BLUE, linewidth=2, linestyle=(0, (5, 3)), label="FUELUSED (fuel plugin)")
a.set_ylabel("gal")
a.legend(frameon=False, loc="upper left", labelcolor=INK)
a.annotate("FUELUSED %.3f\nX-Plane %.3f" % (used[-1], xp[-1]), (m[-1], used[-1]),
           xytext=(-130, -10), textcoords="offset points", color=INK, fontsize=10)
a.set_title("FUELC3 on X-Plane: FUELUSED against the sim's own burn (SR22, session 044f09f649b4)",
            color=INK, fontsize=11, loc="left")
b.plot(m, diff, color=INK2, linewidth=2)
b.axhline(0, color=INK2, linewidth=0.8)
b.set_ylabel("FUELDIFF, gal")
b.set_ylim(-0.05, 0.05)
b.set_xlabel("minutes since 1 TANKS (06:32:21Z, 2026-12-14)")
b.annotate("worst %.3f gal; end %.3f gal (%.1f%% of the burn)" % (min(diff), diff[-1], 100 * -diff[-1] / xp[-1]),
           (m[-1], diff[-1]), xytext=(-330, -22), textcoords="offset points", color=INK, fontsize=10)
fig.tight_layout()
fig.savefig("fuelused_vs_xplane.png", facecolor=SURF)
