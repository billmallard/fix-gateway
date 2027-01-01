#!/usr/bin/env python3
"""ATTEXIT1: one flight's checks, its table and its plot.

    python analyze.py RUN            # RUN/summary.json, RUN/checks.md, RUN/plot.png

Reads RUN/steps.jsonl (the script's judged steps), RUN/fix.jsonl (the bus at
5 Hz), RUN/truth.jsonl (X-Plane at 20 Hz), RUN/sync.jsonl (the panel against
X-Plane's dials once a second) and RUN/journal.txt (the bench gateway's
journal for the run). Each check is the brief's definition of done, in order.
"""
import gzip
import json
import os
import re
import sys

LEGS = {2: "JOBOT-ALDOH", 3: "ALDOH-UVAXE", 4: "UVAXE-TEMKY (after the fly-by)", 5: "TEMKY-RW10"}
SETTLE_S = 60.0     # NAV takes the leg about 1 nm out; "holds" is judged from a minute after
JOURNAL_BAD = re.compile(r"mistrack|miscompare|MISCOMPARE|disconnected|NAV lost|Inner loop lost")


def rows(path):
    op = gzip.open if path.endswith(".gz") else open
    if not os.path.exists(path) and os.path.exists(path + ".gz"):
        path, op = path + ".gz", gzip.open
    with op(path, "rt") as f:
        return [json.loads(line) for line in f if line.strip()]


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def analyze(run):
    steps = rows(os.path.join(run, "steps.jsonl"))
    st = {s["step"]: s for s in steps}
    bus = rows(os.path.join(run, "fix.jsonl"))
    sync = rows(os.path.join(run, "sync.jsonl"))
    t_nav, t_end = st["nav"]["t"], st["legs"]["t"]
    # NAV: from the capture (the nav step ends 30 s after it) to the end of the legs
    t_cap = t_nav - 30.0
    per, seq, dropped, last = {}, [], [], None
    for r in bus:
        if not t_cap <= r["t"] <= t_end:
            continue
        lg, x = num(r.get("FPLACTLEG")), num(r.get("FPLXTK"))
        if lg is None:
            continue
        lg = int(lg)
        if last is not None and lg != last:
            seq.append({"t": round(r["t"] - t_cap, 1), "to": lg, "msg": r.get("FPLMSG")})
        last = lg
        if r.get("APLAT") != "GPS":
            dropped.append(round(r["t"] - t_cap, 1))
        if r["t"] < t_cap + SETTLE_S:
            continue
        p = per.setdefault(lg, {"xtk_max_nm": 0.0, "bank_max_deg": 0.0})
        if x is not None:
            p["xtk_max_nm"] = round(max(p["xtk_max_nm"], abs(x)), 3)
        roll = num(r.get("ROLL"))
        if roll is not None:
            p["bank_max_deg"] = round(max(p["bank_max_deg"], abs(roll)), 1)
    judged = {}
    for r in sync:
        for k, v in r.items():
            if isinstance(v, dict) and v.get("judged", True):
                j = judged.setdefault(k, [0, 0])
                j[0] += 1
                j[1] += 0 if v.get("ok") else 1
    jpath = os.path.join(run, "journal.txt")
    journal = []
    if os.path.exists(jpath):
        with open(jpath) as f:
            journal = [line.rstrip() for line in f if JOURNAL_BAD.search(line)]
    t_go, t_done = steps[0]["t"], st.get("end", st["legs"])["t"]
    asked = []      # the script's own disconnects
    for k in ("disc_ap", "disc"):
        if k in st:
            asked.append(st[k]["t"])

    def jt(line):
        m = re.search(r"(\d{8})-(\d\d):(\d\d):(\d\d)", line)
        if not m:
            return None
        import calendar
        import time as _t
        d = m.group(1)
        return calendar.timegm(_t.strptime("%s %s:%s:%s" % (d, m.group(2), m.group(3), m.group(4)),
                                           "%Y%m%d %H:%M:%S"))
    in_flight = []
    for line in journal:
        t = jt(line)
        if t is None or not t_go - 2 <= t <= t_done + 2:
            continue
        if "disconnected" in line and any(abs(t - a) < 3 for a in asked):
            continue
        in_flight.append(line.split("guidance - ")[-1] if "guidance - " in line else line)
    v1, v5 = st.get("vs1000", {}), st.get("vs500", {})
    truth = rows(os.path.join(run, "truth.jsonl"))

    def alt_rate(step):
        """X-Plane's indicated altitude, its rate over the settled part of the
        step (a third in, to 60 percent, before the capture). local_vy is
        geometric and reads steeper off a standard atmosphere (e4: -613
        against -499 for VS -500), so the indicated altitude is the truth."""
        w = [r for r in truth if (r.get("step") or (r.get("tag") or {}).get("step")) == step]
        w = w[len(w) // 3:int(len(w) * 0.6)]
        if len(w) < 20:
            return None
        return round((w[-1]["alt"] - w[0]["alt"]) / (w[-1]["t"] - w[0]["t"]) * 60.0)
    r1, r5 = alt_rate("vs1000"), alt_rate("vs500")
    checks = [
        ("NAV captures and holds every leg, the fly-by included; no NAV lost before the plan ends",
         bool(per) and not dropped and st["legs"].get("end_leg") == 5,
         "captured %.1f s after the press, %s nm out; from a minute after, worst cross-track per leg %s; NAV left at %s"
         % (st["nav"]["captured_after_s"], st["nav"]["xtk_30s_after"][0],
            ", ".join("%s %.3f nm (bank %.1f)" % (LEGS.get(k, k), v["xtk_max_nm"], v["bank_max_deg"])
                      for k, v in sorted(per.items())), dropped[:3] or "never")),
        ("VS -1,000 held within 10 percent once settled (bus, and X-Plane's indicated altitude)",
         v1.get("within_10pct") is True and r1 is not None and 900 <= -r1 <= 1100,
         "bus %s (%s to %s); X-Plane's indicated altitude %s fpm; local_vy %s"
         % (v1.get("bus_mean"), v1.get("bus_min"), v1.get("bus_max"), r1, v1.get("truth_mean"))),
        ("VS -500 held within 10 percent once settled (bus, and X-Plane's indicated altitude)",
         v5.get("within_10pct") is True and r5 is not None and 450 <= -r5 <= 550,
         "bus %s (%s to %s); X-Plane's indicated altitude %s fpm; local_vy %s"
         % (v5.get("bus_mean"), v5.get("bus_min"), v5.get("bus_max"), r5, v5.get("truth_mean"))),
        ("each ALT capture overshoots by 50 ft or less",
         all(s.get("captured") and s.get("overshoot_ft", 99) <= 50 for s in (v1, v5)),
         "from -1,000: %s ft over; from -500: %s ft over" % (v1.get("overshoot_ft"), v5.get("overshoot_ft"))),
        ("the descent after at least 60 s level starts and holds",
         st.get("level", {}).get("secs", 0) >= 60 and v5.get("captured") is True,
         "level %s s at %s ft (%s to %s); then VS -500 as above" % (
             st.get("level", {}).get("secs"), st.get("level", {}).get("at_ft"),
             st.get("level", {}).get("low_ft"), st.get("level", {}).get("high_ft"))),
        ("the panel's NAV course, heading bug, selected altitude and baro match X-Plane's throughout",
         st.get("sync", {}).get("result") == "PASS",
         "; ".join("%s %d samples, %d out" % (k, n, b) for k, (n, b) in sorted(judged.items()))
         + "; held out past 3 s: %s" % (st.get("sync", {}).get("failures") or "none")),
        ("no mistrack, miscompare or unasked disconnect in the journal", not in_flight,
         "; ".join(in_flight) or "none"),
        ("LVL once, and both disconnects", all(k in st for k in ("lvl", "disc_ap", "disc")),
         "LVL from %s fpm level in %s s; AP key off in %s s; DISC off in %s s" % (
             st["lvl"].get("from_vs"), st["lvl"].get("level_after_s"),
             st.get("disc_ap", {}).get("disengaged_after_s"), st.get("disc", {}).get("disengaged_after_s"))),
    ]
    out = {"run": os.path.basename(run.rstrip("/")), "result": st.get("end", {}).get("result"),
           "checks": [{"check": c, "pass": p, "numbers": n} for c, p, n in checks],
           "per_leg": per, "sequenced": seq}
    with open(os.path.join(run, "summary.json"), "w") as f:
        json.dump(out, f, indent=1)
    with open(os.path.join(run, "checks.md"), "w") as f:
        f.write("| Check | Result | Numbers |\n|---|---|---|\n")
        for c, p, n in checks:
            f.write("| %s | %s | %s |\n" % (c, "PASS" if p else "FAIL", n.replace("|", "/")))
    plot(run, bus, steps, truth)
    return out


def plot(run, bus, steps, truth):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ink, ink2, grid = "#0b0b0b", "#52514e", "#e4e3df"
    blue = "#2a78d6"
    t0 = steps[0]["t"]
    T = [(r["t"] - t0) / 60.0 for r in bus]

    def s(k):
        return [num(r.get(k)) for r in bus]
    fig = plt.figure(figsize=(13, 9), facecolor="#fcfcfb")
    gs = fig.add_gridspec(4, 2, width_ratios=[1, 1.6], hspace=0.35, wspace=0.18)
    panels = [("Altitude (ft)", [("ALT", blue, "indicated"), ("ALTSEL", ink2, "ALTSEL")]),
              ("Vertical speed (fpm)", [("VS", blue, "bus VS"), ("VSSEL", ink2, "VSSEL")]),
              ("Cross-track (nm, + right)", [("FPLXTK", blue, "FPLXTK")]),
              ("Bank (deg)", [("ROLL", blue, "ROLL")])]
    axes = []
    for i, (title, series) in enumerate(panels):
        ax = fig.add_subplot(gs[i, 1], sharex=axes[0] if axes else None)
        for k, c, lab in series:
            ax.plot(T, s(k), color=c, lw=1.6 if c == blue else 1.0,
                    ls="-" if c == blue else "--", label=lab)
        if title.startswith("Vertical"):
            ax.set_ylim(-1300, 400)
        if title.startswith("Cross"):
            ax.set_ylim(-0.5, 0.5)
        ax.set_title(title, loc="left", fontsize=10, color=ink)
        if len(series) > 1:
            ax.legend(loc="upper right", fontsize=8, frameon=False)
        axes.append(ax)
    for ax in axes:
        ax.grid(color=grid, lw=0.6)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.tick_params(colors=ink2, labelsize=8)
        for stp in steps:
            if stp["step"] in ("lvl", "hdg", "nav", "vs1000", "level", "vs500", "legs", "disc"):
                ax.axvline((stp["t"] - t0) / 60.0, color=grid, lw=0.8)
    marks = [stp for stp in steps if stp["step"] in ("hdg", "nav", "vs1000", "level", "vs500", "legs")]
    for i, stp in enumerate(marks):     # each label at the end of its step, on two rows
        axes[0].text((stp["t"] - t0) / 60.0, 1.03 + 0.12 * (i % 2), stp["step"],
                     transform=axes[0].get_xaxis_transform(), fontsize=7, color=ink2, ha="right")
    axes[-1].set_xlabel("minutes after GO", color=ink2, fontsize=9)
    ax = fig.add_subplot(gs[:, 0])
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import plan as planmod
    p = planmod.build()["route"][:5]
    ax.plot([w["lon"] for w in p], [w["lat"] for w in p], color=ink2, lw=1.0, ls="--", label="plan")
    for w in p:
        ax.annotate(w["id"], (w["lon"], w["lat"]), fontsize=8, color=ink, xytext=(4, 4),
                    textcoords="offset points")
    lat = [r.get("lat") for r in truth if r.get("lat") and r.get("paused", 1) < 0.5]
    lon = [r.get("lon") for r in truth if r.get("lat") and r.get("paused", 1) < 0.5]
    ax.plot(lon, lat, color=blue, lw=1.6, label="flown (X-Plane)")
    ax.set_aspect(1 / 0.81)
    ax.set_title("Ground track", loc="left", fontsize=10, color=ink)
    ax.legend(loc="lower right", fontsize=8, frameon=False)
    ax.grid(color=grid, lw=0.6)
    ax.tick_params(colors=ink2, labelsize=8)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    fig.suptitle("ATTEXIT1 %s: JOBOT, then KSVH RNAV 10 from ALDOH, bench gateway in attitude"
                 % os.path.basename(run.rstrip("/")), x=0.06, ha="left", fontsize=12, color=ink)
    fig.savefig(os.path.join(run, "plot.png"), dpi=110, facecolor=fig.get_facecolor())


if __name__ == "__main__":
    o = analyze(sys.argv[1])
    for c in o["checks"]:
        print("PASS" if c["pass"] else "FAIL", "-", c["check"], "::", c["numbers"])
