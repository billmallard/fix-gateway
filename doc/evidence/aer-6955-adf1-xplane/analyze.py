"""AER-6955: score capture.csv. Usage: analyze.py <capture.csv> <outdir>

Per phase: rows, the bus flags seen, and the bus against X-Plane's own ADF
indicator (adf1_relative_bearing_deg wrapped, adf1_bearing_deg_mag) and
against the NASR geometry (great-circle bearing to HGT + MAGVAR, since the
bus's magnetic = true + MAGVAR, as TRACKM). Writes summary.txt and bearing.png.
"""
import csv
import sys
from collections import OrderedDict

src, out = sys.argv[1], sys.argv[2]
rows = list(csv.DictReader(open(src)))


def f(r, k):
    try:
        return float(r[k])
    except (KeyError, ValueError):
        return None


def d(a, b):
    """Signed angle a - b, in [-180, 180)."""
    return (a - b + 180.0) % 360.0 - 180.0


lines = []
phases = OrderedDict()
for r in rows:
    phases.setdefault(r["phase"], []).append(r)
for name, rs in phases.items():
    flags = OrderedDict()
    for k in ("ADF1RB", "ADF1BRG", "BRG2", "ADF1MODE", "ADF1FREQ"):
        flags[k] = sorted({r[k + "_flags"] or "-" for r in rs})
    modes = sorted({r["ADF1MODE"] for r in rs})
    freqs = sorted({r["ADF1FREQ"] for r in rs})
    xpf = sorted({r["xp_freq_raw"] for r in rs})
    xpp = sorted({r["xp_power"] for r in rs})
    lines.append(f"{name}: {len(rs)} rows; mode {modes}; bus freq {freqs}; "
                 f"xp freq {xpf}; xp power {xpp}; flags {dict(flags)}")
    good = [r for r in rs if not r["ADF1RB_flags"] and f(r, "xp_rb") is not None]
    if good:
        rb = [abs(d(f(r, "ADF1RB"), f(r, "xp_rb") % 360.0)) for r in good]
        brg = [abs(d(f(r, "ADF1BRG"), f(r, "xp_brg_mag"))) for r in good
               if not r["ADF1BRG_flags"]]
        geo = [abs(d(f(r, "ADF1BRG"), f(r, "nasr_brg_true") + f(r, "xp_magvar")))
               for r in good if not r["ADF1BRG_flags"] and f(r, "nasr_brg_true") is not None]
        b2 = [abs(d(f(r, "BRG2"), f(r, "ADF1BRG"))) for r in good if not r["BRG2_flags"]]

        def st(x):
            if not x:
                return "n/a"
            x = sorted(x)
            return f"n={len(x)} median {x[len(x) // 2]:.2f} max {x[-1]:.2f}"
        lines.append(f"    |ADF1RB - xp rb|: {st(rb)}")
        lines.append(f"    |ADF1BRG - xp adf1_bearing_deg_mag|: {st(brg)}")
        lines.append(f"    |ADF1BRG - NASR bearing to HGT (mag)|: {st(geo)}")
        lines.append(f"    |BRG2 (BRG2SRC=4) - ADF1BRG|: {st(b2)}")
# The bus against X-Plane's own two ADF indicators, and those against each
# other: ADF1BRG is HEAD (mag_psi on this bench) + ADF1RB, so a gap to
# adf1_bearing_deg_mag that X-Plane also has against itself is X-Plane's.
ok = [r for r in rows if not r["ADF1BRG_flags"] and f(r, "xp_brg_mag") is not None
      and f(r, "xp_mag_psi") is not None and f(r, "xp_rb") is not None]


def pct(x):
    x = sorted(x)
    return (f"n={len(x)} median {x[len(x) // 2]:.3f} p99 {x[int(len(x) * .99)]:.3f} "
            f"max {x[-1]:.3f}") if x else "n/a"


own = [(f(r, "xp_mag_psi") + f(r, "xp_rb")) % 360.0 for r in ok]
lines.append("identity check (rows with ADF1BRG valid):")
lines.append("    |ADF1BRG - (xp mag_psi + xp adf1_relative_bearing_deg)|: "
             + pct([abs(d(f(r, "ADF1BRG"), o)) for r, o in zip(ok, own)]))
lines.append("    |(xp mag_psi + xp rel brg) - xp adf1_bearing_deg_mag|, X-Plane against itself: "
             + pct([abs(d(o, f(r, "xp_brg_mag"))) for r, o in zip(ok, own)]))
lines.append("    |ADF1BRG - xp adf1_bearing_deg_mag|: "
             + pct([abs(d(f(r, "ADF1BRG"), f(r, "xp_brg_mag"))) for r in ok]))
# Steady: 10 s clear of each retune or power-on (capture.log), 1 nm clear of HGT.
events = [ln[:20] for ln in open(src.replace("capture.csv", "capture.log"))
          if "bus ADF1FREQ <-" in ln or "adf1_power 2" in ln]
events = [e.replace("Z", "") for e in events]


def clear(r):
    t = r["utc"][:19]
    for e in events:
        dt = (int(t[11:13]) - int(e[11:13])) * 3600 + (int(t[14:16]) - int(e[14:16])) * 60 \
            + int(t[17:19]) - int(e[17:19])
        if 0 <= dt < 10:
            return False
    return (f(r, "nasr_nm") or 0) > 1.0 and r is not rows[0]


steady = [r for r in ok if clear(r)]
lines.append("    steady (10 s after each retune/power-on and the first row out, beyond 1 nm of HGT): "
             "|ADF1BRG - xp adf1_bearing_deg_mag| "
             + pct([abs(d(f(r, "ADF1BRG"), f(r, "xp_brg_mag"))) for r in steady]))
lines.append("    same rows, |ADF1BRG - (NASR bearing to HGT + MAGVAR)|: "
             + pct([abs(d(f(r, "ADF1BRG"), f(r, "nasr_brg_true") + f(r, "xp_magvar")))
                    for r in steady if f(r, "nasr_brg_true") is not None]))
nm = [f(r, "nasr_nm") for r in rows if f(r, "nasr_nm") is not None]
if nm:
    lines.append(f"distance to HGT: start {nm[0]:.1f} nm, closest {min(nm):.2f} nm, end {nm[-1]:.1f} nm")
open(f"{out}/summary.txt", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:
    sys.exit(0)
t = list(range(len(rows)))
fig, ax = plt.subplots(3, 1, figsize=(11, 8), sharex=True)
ax[0].plot(t, [f(r, "xp_rb") % 360 if f(r, "xp_rb") is not None else None for r in rows],
           color="#888", lw=3, label="X-Plane adf1_relative_bearing_deg (wrapped)")
ax[0].plot(t, [f(r, "ADF1RB") for r in rows], color="#1f5fbf", lw=1, label="bus ADF1RB")
ax[0].set_ylabel("relative bearing, deg")
ax[1].plot(t, [f(r, "xp_brg_mag") for r in rows], color="#888", lw=3,
           label="X-Plane adf1_bearing_deg_mag")
ax[1].plot(t, [f(r, "ADF1BRG") for r in rows], color="#1f5fbf", lw=1, label="bus ADF1BRG")
ax[1].plot(t, [(f(r, "nasr_brg_true") + f(r, "xp_magvar")) % 360
               if f(r, "nasr_brg_true") is not None else None for r in rows],
           color="#c0392b", lw=1, ls="--", label="NASR bearing to HGT + MAGVAR")
ax[1].set_ylabel("magnetic bearing, deg")
flag_rows = [(1 if r["ADF1RB_flags"].find("f") >= 0 else 0.5 if r["ADF1RB_flags"].find("b") >= 0 else 0)
             for r in rows]
ax[2].step(t, flag_rows, where="post", color="#1f5fbf")
ax[2].set_yticks([0, 0.5, 1])
ax[2].set_yticklabels(["good", "bad", "fail"])
ax[2].set_ylabel("ADF1RB")
ax[2].set_xlabel("sample (5 Hz)")
start = 0
for name, rs in phases.items():
    for a in ax:
        a.axvline(start, color="#ccc", lw=0.5)
    ax[2].text(start + 2, 1.05, name, fontsize=8)
    start += len(rs)
for a in ax[:2]:
    a.legend(loc="lower left", fontsize=8)
fig.suptitle("ADF1 on X-Plane, Hunter Liggett NDB 209 kHz: bus vs the sim's own ADF indicator")
fig.tight_layout()
fig.savefig(f"{out}/bearing.png", dpi=110)
