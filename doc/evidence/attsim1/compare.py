#!/usr/bin/env python3
"""ATTSIM1: the model against the two recordings, and one law change on both.

    PYTHONPATH=.:src python3 doc/evidence/attsim1/compare.py [OUT.md]

from the repository root. Three flights on tests/sr22_model.py:

1. **ATTX1's steps**, closed loop: this branch's guidance computer on
   ``SR22Fitted``, from the recorded hand-over state, commanded as
   ``attx1_flight.py`` commanded X-Plane (the same presses, settings and
   waits, judged on the model's state as the script judged X-Plane's).
2. **ATTPROBE1's vertical speed loop**, closed loop: the probe's own law
   (``attprobe.py`` ``vs_writes``: a rate-limited flight path command, the
   level pitch as feed-forward, a PI term) on ``Airframe``, from the recorded
   state, through the same phases.
3. **The law change**: the guidance computer's law (``laws.fd_pitch``, no
   integral) through ATTPROBE1's phases on the model, beside (2). X-Plane
   flew both laws: ATTX1 the first, ATTPROBE1 the second.

Each recorded rate is on the measure its law flew: ATTX1's law read the
altimeter's rate (``VS`` on the bus is X-Plane's ``vh_ind_fpm``), the probe
read the geometric rate (``local_vy``); the two parted by up to 60 fpm in
X-Plane's weather. The model has one altitude, so its rate is set beside
the one its law flew, and both recorded rates are shown.
"""

import gzip
import importlib
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

import fixgw.database as fixdb  # noqa: E402
from fixgw import quorum  # noqa: E402
from fixgw.plugins.guidance import laws  # noqa: E402
from tests.plugins.guidance.test_guidance import DT, Flight  # noqa: E402
from tests.sr22_model import Airframe, SR22Fitted  # noqa: E402

KT = 0.514444
FPM = 196.850394
EV = os.path.join(HERE, "..")


def load(path):
    return [json.loads(line) for line in gzip.open(os.path.join(EV, path))]


def fresh_db():
    importlib.reload(fixdb)
    importlib.reload(quorum)
    quorum.nodeid = 1
    quorum.vote_key = "QVOTE1"
    fixdb.init("src/fixgw/config/database.yaml")
    for _ in range(300):
        try:
            if fixdb.get_raw_item("ZZLOADER") is not None:
                break
        except Exception:
            pass
        time.sleep(0.1)
    return fixdb


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


# --------------------------------------------------------------------------
# 1. ATTX1's steps on the guidance computer
# --------------------------------------------------------------------------
class Script:
    """attx1_flight.py's steps, on the model's clock."""

    def __init__(self, f):
        self.f, self.out = f, {}

    def wait(self, cond, limit_s):
        t = 0.0
        while t < limit_s:
            if cond():
                return round(t, 1)
            self.f.step()
            t += DT
        return None

    def hold(self, s, each=None):
        for _ in range(int(round(s / DT))):
            self.f.step()
            if each:
                each()

    def vs(self):
        """The height's rate, as the script judged X-Plane's (``local_vy``)."""
        return self.f.il.air.vs_fpm

    def lvl(self):
        f, vs = self.f, []
        f.press("LVL")
        took = self.wait(lambda: f.r("APENG") is True, 5.0)
        level = self.wait(lambda: vs.append(self.vs()) or (abs(self.vs()) < 150 and abs(f.il.bank) < 3), 60.0)
        self.hold(8.0, lambda: vs.append(self.vs()))
        up = max(vs)
        down = min(vs[vs.index(up):])
        self.out["lvl"] = dict(took=took, level_after_s=level, peak_up=up, then_down=down)

    def alt_hold(self, name, secs=30.0):
        f, alts = self.f, []
        f.press("ALT")
        self.wait(lambda: f.r("APVERT") == "ALT", 5.0)
        ref = f.r("APALTREF")
        self.hold(secs, lambda: alts.append(f.il.alt_ft))
        self.out[name] = dict(ref=ref, low=min(alts) - ref, high=max(alts) - ref)

    def vs_capture(self, name, delta_ft, rate, limit_s=170.0):
        f = self.f
        sel = int(round((f.il.alt_ft + delta_ft) / 100.0)) * 100
        f.set("ALTSEL", sel)
        f.set("VSSEL", int(rate))
        ias0 = f.il.air.ias_kt
        self.hold(0.5)
        f.press("VS")
        self.wait(lambda: f.r("APVERT") == "VS", 5.0)
        t90 = self.wait(lambda: self.vs() / rate >= 0.9, 40.0)
        rates, pitch, cap = [], [], None
        t = 0.0
        while t < limit_s and f.r("APVERT") != "ALT":
            if f.r("APALTCAP") is True and cap is None:
                cap = abs(f.il.alt_ft - sel)
            if cap is None and t90 is not None:
                rates.append(f.il.vs_fpm)       # the VSI: the law's own measure
                pitch.append(f.il.air.pitch)
            f.step()
            t += DT
        peak = []
        self.hold(25.0, lambda: peak.append((f.il.alt_ft - sel) * (1 if rate > 0 else -1)))
        q = len(rates) // 4
        self.out[name] = dict(t90=t90, rate=mean(rates[q:]), pitch=mean(pitch[q:]), ias_from=ias0,
                              ias_to=f.il.air.ias_kt, cap_ft=cap, overshoot=max(0.0, max(peak)))

    def hdg(self, name, delta):
        f, most = self.f, [0.0]
        bug = round((f.il.heading + delta) % 360.0)
        f.set("HEADBUG", bug)
        self.hold(0.5)
        if f.r("APLAT") != "HDG":
            f.press("HDG")
        self.wait(lambda: f.r("APLAT") == "HDG", 5.0)

        def there():
            most[0] = max(most[0], abs(f.il.bank))
            return abs((f.il.heading - bug + 180) % 360 - 180) < 2.0 and abs(f.il.bank) < 3.0
        on = self.wait(there, 100.0)
        self.hold(6.0)
        self.out[name] = dict(on_bug_s=on, most_bank=most[0])

    def vs_only(self, name, rate, secs):
        f = self.f
        f.set("ALTSEL", int(round((f.il.alt_ft + (4000 if rate > 0 else -4000)) / 100.0)) * 100)
        f.set("VSSEL", int(rate))
        self.hold(0.5)
        f.press("VS")
        self.wait(lambda: f.r("APVERT") == "VS", 5.0)
        t90 = self.wait(lambda: self.vs() / rate >= 0.9, 40.0)
        ias0, rates, pitch = f.il.air.ias_kt, [], []
        self.hold(secs, lambda: (rates.append(f.il.vs_fpm), pitch.append(f.il.air.pitch)))
        q = len(rates) // 3
        self.out[name] = dict(t90=t90, rate=mean(rates[q:]), pitch=mean(pitch[q:]), ias_from=ias0,
                              ias_to=f.il.air.ias_kt)


def attx1_on_model():
    truth = load("attx1/flight/truth.jsonl.gz")
    r0 = next(r for r in truth if r.get("step") == "lvl")
    f = Flight(fresh_db(), heading=r0["hdg_mag"], alt=r0["alt"], tas=r0["tas_ms"] / KT,
               standin=SR22Fitted)
    f.il.air = Airframe(tas_kt=r0["tas_ms"] / KT, pitch=r0["pitch"], bank=r0["roll"],
                        vs_fpm=r0["vy_ms"] * FPM, heading=r0["hdg_mag"], alt_ft=r0["alt"])
    f.il._sync()
    f.write_sensors()
    f.write_sensors()
    s = Script(f)
    s.lvl()
    s.alt_hold("alt")
    s.vs_capture("descend_500", -500, -500)
    s.vs_capture("climb_500", +400, +500)
    s.hdg("hdg_right", +60)
    s.hdg("hdg_left", -90)
    s.vs_only("descend_1000", -1000, 35.0)
    s.out["flown_s"] = f.il.t
    f.gc.close()
    f.il.close()
    return s.out


def attx1_recorded():
    """The same measures from the recording, both rates."""
    truth = load("attx1/flight/truth.jsonl.gz")
    steps = {}
    for line in open(os.path.join(EV, "attx1", "flight", "steps.jsonl")):
        rec = json.loads(line)
        steps.setdefault(rec["step"], rec)
    out = {}
    lv = [r for r in truth if r.get("step") == "lvl"]
    alt_vs = [r["vs_ind"] for r in lv]
    geo = [r["vy_ms"] * FPM for r in lv]
    out["lvl"] = dict(level_after_s=steps["lvl"]["level_after_s"],
                      peak_up=max(geo), then_down=min(geo[geo.index(max(geo)):]),
                      peak_up_alt=max(alt_vs), then_down_alt=min(alt_vs[alt_vs.index(max(alt_vs)):]))
    for name in ("descend_500", "climb_500", "descend_1000"):
        rec, rows = steps[name], [r for r in truth if r.get("step") == name]
        t0 = rows[0]["t"]
        # the script's window: after 90% of the rate, before the capture, less its first part
        start = t0 + 0.5 + rec["taken_after_s"] + rec["t90_s"]
        end = t0 + 0.5 + rec["taken_after_s"] + (rec["capture_started"][0] if rec.get("capture_started")
                                                 else 35.0)
        w = [r for r in rows if start <= r["t"] <= end]
        w = w[len(w) // (4 if rec.get("capture_started") else 3):]
        out[name] = dict(t90=rec["t90_s"], rate_alt=mean(r["vs_ind"] for r in w),
                         rate_geo=mean(r["vy_ms"] * FPM for r in w), pitch=mean(r["pitch"] for r in w),
                         ias_from=rows[0]["ias"], ias_to=rows[-1]["ias"],
                         cap_ft=(abs(rec["capture_started"][1] - rec["altsel"])
                                 if rec.get("capture_started") else None),
                         overshoot=rec.get("overshoot_ft"))
    for name in ("hdg_right", "hdg_left"):
        out[name] = dict(on_bug_s=steps[name]["on_bug_after_s"], most_bank=steps[name]["most_bank"])
    return out


# --------------------------------------------------------------------------
# 2 and 3. ATTPROBE1's phases, two laws, on the model
# --------------------------------------------------------------------------
PROBE_PHASES = (("d500", -500.0, 60.0), ("lvl1", 0.0, 20.0), ("d1000", -1000.0, 40.0),
                ("lvl2", 0.0, 20.0), ("c500", 500.0, 30.0))
THETA0 = 0.23               # the probe's level pitch (flight 1 steps.jsonl, "base")


def probe_pi():
    """attprobe.py's vs_writes, as flown."""
    kp, ki, ramp = 0.6, 0.25, 0.6
    st = {"g": 0.0, "i": 0.0}

    def law(air, vs_cmd):           # the probe read local_vy: the height's rate
        tas_fpm = max(air.v, 30.0) * FPM
        gam = math.degrees(math.asin(max(-0.5, min(0.5, air.vs_fpm / tas_fpm))))
        gtgt = math.degrees(math.asin(max(-0.5, min(0.5, vs_cmd / tas_fpm))))
        st["g"] += max(-ramp * DT, min(ramp * DT, gtgt - st["g"]))
        err = st["g"] - gam
        st["i"] = max(-5.0, min(5.0, st["i"] + ki * err * DT))
        return max(THETA0 - 10.0, min(THETA0 + 10.0, THETA0 + st["g"] + kp * err + st["i"]))
    return law


def guidance_fd():
    """The guidance computer's vertical law in VS: laws.fd_pitch on the
    model's own pitch, rate and speed (VS mode with ALTSEL far away)."""
    def law(air, vs_cmd):           # the computer reads VS: the VSI
        return laws.fd_pitch(air.pitch, air.vsi_fpm, vs_cmd, air.tas_kt)
    law.measure = "vsi_fpm"
    return law


def probe_phases_on_model(law):
    truth = load("attprobe1/flight1/truth.jsonl.gz")
    r0 = next(r for r in truth if r.get("step") == "vs_loop" and r.get("phase") == "d500")
    air = Airframe(tas_kt=r0["tas_ms"] / KT, pitch=r0["pitch"], bank=r0["roll"],
                   vs_fpm=r0["vy_ms"] * FPM, alt_ft=r0["alt"])
    out = {}
    for name, vs_cmd, secs in PROBE_PHASES:
        rows = []
        for i in range(int(round(secs / DT))):
            air.command(law(air, vs_cmd), 0.0)
            air.step(DT)
            rows.append(((i + 1) * DT, getattr(air, getattr(law, "measure", "vs_fpm")), air.ias_kt,
                         air.vs_fpm))
        out[name] = phase_measures(rows, vs_cmd)
    return out


def phase_measures(rows, vs_cmd):
    """(t, rate on the law's measure, IAS, the height's rate) rows: 90% of
    the rate after (on the height's rate, as both scripts judged it), the
    second half's mean, the most past the rate, the IAS from and to."""
    t90 = next((round(t, 1) for t, _, _, h in rows if vs_cmd and h / vs_cmd >= 0.9), None)
    late = rows[len(rows) // 2:]
    sign = 1 if vs_cmd > 0 else -1
    past = max(((v - vs_cmd) * sign for _, v, _, _ in rows), default=0.0) if vs_cmd else \
        max(abs(v) for _, v, _, _ in rows[len(rows) // 4:])
    return dict(t90=t90, held=mean(v for _, v, _, _ in late), past=max(0.0, past),
                ias_from=rows[0][2], ias_to=rows[-1][2])


def probe_recorded():
    truth = load("attprobe1/flight1/truth.jsonl.gz")
    out = {}
    for name, vs_cmd, _ in PROBE_PHASES:
        g = [r for r in truth if r.get("step") == "vs_loop" and r.get("phase") == name]
        t0 = g[0]["t"]
        out[name] = phase_measures([(r["t"] - t0, r["vy_ms"] * FPM, r["ias"], r["vy_ms"] * FPM)
                                    for r in g], vs_cmd)
        out[name]["held_alt"] = mean(r["vs_ind"] for r in g[len(g) // 2:])
    return out


# --------------------------------------------------------------------------
def fmt(x, n=0):
    if x is None:
        return "-"
    return ("%%.%df" % n) % x


def table(rows, head):
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def main():
    t0 = time.time()
    model, rec = attx1_on_model(), attx1_recorded()
    took = time.time() - t0
    md = ["## 1. ATTX1's steps: the guidance computer's law, closed loop\n"]
    rows = []
    for name, rate in (("descend_500", -500), ("climb_500", 500), ("descend_1000", -1000)):
        m, r = model[name], rec[name]
        rows.append([name.replace("_", " "), "%d" % rate,
                     "%s / %s" % (fmt(r["t90"], 1), fmt(m["t90"], 1)),
                     "%s (%s geometric) / %s" % (fmt(r["rate_alt"]), fmt(r["rate_geo"]), fmt(m["rate"])),
                     "%s / %s" % (fmt(r["pitch"], 2), fmt(m["pitch"], 2)),
                     "%s to %s / %s to %s" % (fmt(r["ias_from"]), fmt(r["ias_to"]),
                                              fmt(m["ias_from"]), fmt(m["ias_to"])),
                     "%s / %s" % (fmt(r["cap_ft"]), fmt(m.get("cap_ft"))),
                     "%s / %s" % (fmt(r["overshoot"]), fmt(m.get("overshoot")))])
    md.append(table(rows, ["Step", "fpm", "90% after, s", "Rate held, fpm", "Pitch, deg", "IAS, kt",
                           "Capture began, ft out", "Overshoot, ft"]))
    md.append("\nEach cell is X-Plane / the model.\n")
    m, r = model["lvl"], rec["lvl"]
    md.append(table([["LVL from the hand-over", "%s / %s" % (fmt(r["level_after_s"], 1),
                                                             fmt(m["level_after_s"], 1)),
                      "%s (%s geometric) / %s" % (fmt(r["peak_up_alt"]), fmt(r["peak_up"]), fmt(m["peak_up"])),
                      "%s (%s geometric) / %s" % (fmt(r["then_down_alt"]), fmt(r["then_down"]),
                                                  fmt(m["then_down"]))]],
                    ["Step", "Level after, s", "Most climb after, fpm", "Then most descent, fpm"]))
    md.append("")
    md.append(table([[n.replace("_", " "), "%s / %s" % (fmt(rec[n]["on_bug_s"], 1), fmt(model[n]["on_bug_s"], 1)),
                      "%s / %s" % (fmt(rec[n]["most_bank"], 1), fmt(model[n]["most_bank"], 1))]
                     for n in ("hdg_right", "hdg_left")],
                    ["Step", "On the bug after, s", "Most bank, deg"]))
    md.append("\nThe model flew these steps, %.0f s of flight, in %.1f s.\n" % (model["flown_s"], took))

    xp_pi, m_pi, m_fd = probe_recorded(), probe_phases_on_model(probe_pi()), probe_phases_on_model(guidance_fd())
    md.append("## 2. ATTPROBE1's vertical speed loop, closed loop\n")
    rows = []
    for name, vs_cmd, _ in PROBE_PHASES:
        x, m = xp_pi[name], m_pi[name]
        rows.append([name, "%d" % vs_cmd, "%s / %s" % (fmt(x["t90"], 1), fmt(m["t90"], 1)),
                     "%s (%s altimeter) / %s" % (fmt(x["held"]), fmt(x["held_alt"]), fmt(m["held"])),
                     "%s / %s" % (fmt(x["past"]), fmt(m["past"])),
                     "%s to %s / %s to %s" % (fmt(x["ias_from"]), fmt(x["ias_to"]),
                                              fmt(m["ias_from"]), fmt(m["ias_to"]))])
    md.append(table(rows, ["Phase", "fpm", "90% after, s", "Held (second half), fpm",
                           "Most past the rate, fpm", "IAS, kt"]))
    md.append("\nEach cell is X-Plane / the model. For a level phase, \"most past\" is the most rate "
              "either way after its first quarter.\n")

    md.append("## 3. One law change, on X-Plane and on the model\n")
    rows = []
    for (xn, pn, rate) in (("descend_500", "d500", -500), ("climb_500", "c500", 500),
                           ("descend_1000", "d1000", -1000)):
        rows.append(["%d" % rate,
                     "%s / %s" % (fmt(rec[xn]["t90"], 1), fmt(xp_pi[pn]["t90"], 1)),
                     "%s / %s" % (fmt(m_fd[pn]["t90"], 1), fmt(m_pi[pn]["t90"], 1)),
                     "%s / %s" % (fmt(rec[xn]["rate_alt"] / rate * 100), fmt(xp_pi[pn]["held"] / rate * 100)),
                     "%s / %s" % (fmt(m_fd[pn]["held"] / rate * 100), fmt(m_pi[pn]["held"] / rate * 100)),
                     "%s / %s" % (fmt(m_fd[pn]["past"]), fmt(m_pi[pn]["past"]))])
    md.append(table(rows, ["fpm", "X-Plane 90% after, s", "Model 90% after, s", "X-Plane held, %",
                           "Model held, %", "Model most past, fpm"]))
    md.append("\nEach cell is the guidance computer's law (`laws.fd_pitch`) / the probe's PI law. "
              "X-Plane's are two flights (ATTX1 for the first law, ATTPROBE1 for the second); the model's "
              "are one sequence, ATTPROBE1's phases, flown by each law.\n")
    text = "\n".join(md)
    print(text)
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w") as fh:
            fh.write(text + "\n")


if __name__ == "__main__":
    main()
