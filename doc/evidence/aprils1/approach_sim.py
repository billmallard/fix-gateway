#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  APRILS1 (AER-9629, fix-gateway#900): a point-mass study of the localizer
#  and glideslope laws proposed in doc/coupled_approaches.md. Design
#  evidence only; nothing here is flown or shipped.

"""Sizes the LOC and GS laws of doc/coupled_approaches.md, sections 4 and 5.

The airplane is a point mass at a fixed true airspeed in a steady wind. Its
bank follows a roll command at 5 deg/s (ROLLIN1) through a 0.7 s lag; the
roll command is 1 deg of bank per deg of track error, clamped to the bank
limit, as the flight director's roll law. Its vertical speed follows the
commanded rate through a 2.5 s lag at no more than 0.1 g, as the
flight-path law's modelled response (doc/flight_guidance.md 5). The radio
is an ideal localizer and glideslope with an optional beam bend, sampled at
the guidance computer's 10 Hz, and the needles are the bus's: CDI and GSI
at +/-1 full scale, 2.5 dots.

The localizer's course width is tailored to 700 ft at the threshold
(AIM 1-1-9), so full scale is 350 ft there and grows with the distance to
the antenna, which sits ``ant_ft`` past the threshold. The glideslope's
full scale is 0.7 deg at a 3 deg path (0.24 x the angle), measured from a
point ``gs_ft`` past the threshold.

Three lateral laws are compared:

- ``vor``: VORNAV1's angular law as built, the needle read as 10 deg full
  scale and 3 deg of intercept per deg. What a localizer would get today
  if the refusal were simply lifted.
- ``angular``: the same law on the localizer's own scale, a fixed gain
  sized for the threshold, with no distance.
- ``distance``: the needle made a cross-track from an estimated distance to
  the antenna, then the GPS law, atan(XTK / (GS x T)), with T held at
  ``t_far`` outside the FAF and ``t_near`` inside it.

Run: python3 doc/evidence/aprils1/approach_sim.py  (writes results.md and,
with --plot, the PNGs beside it)
"""

import argparse
import math
import os
import random

FT_PER_NM = 6076.12
KT_TO_FPS = FT_PER_NM / 3600.0
G = 32.174
DT = 0.1
GUST_TAU_S = 4.0
NEEDLE_DELAY_S = 0.5     # radio, bus and the law's sample, together


def bank_limit(tas_kt, cap=25.0, rate_dps=3.0):
    """HDG's bank limit: the lesser of ``cap`` and a standard-rate turn
    (guidance ``laws.bank_limit``)."""
    v = tas_kt * KT_TO_FPS
    return min(cap, math.degrees(math.atan(v * math.radians(rate_dps) / G)))


def wrap180(a):
    return (a + 180.0) % 360.0 - 180.0


class Radio:
    """An ideal ILS on a runway whose threshold is at x = 0, the approach
    flown toward +x. y is feet left of the course (CDI positive: fly right).
    z is feet above the threshold."""

    def __init__(self, ant_ft=7000.0, gs_ft=1000.0, gpa=3.0, bend=0.0,
                 bend_ft=4000.0, seed=0):
        self.ant_ft, self.gs_ft, self.gpa = ant_ft, gs_ft, gpa
        self.half_w = math.degrees(math.atan2(350.0, ant_ft))
        self.half_w = max(1.5, min(3.0, self.half_w))     # 3 to 6 deg wide
        self.gs_fs = 0.24 * gpa                            # 0.7 deg at 3 deg
        self.bend, self.bend_ft = bend, bend_ft
        rnd = random.Random(seed)
        self.phase = rnd.uniform(0, 2 * math.pi)

    def cdi(self, x, y):
        d = self.ant_ft - x                                # to the antenna
        ang = math.degrees(math.atan2(y, d))
        ang += self.bend * self.half_w * math.sin(x / self.bend_ft * 2 * math.pi + self.phase)
        return max(-1.0, min(1.0, ang / self.half_w))     # left of the course: fly right, +

    def gsi(self, x, z):
        d = self.gs_ft - x
        ang = math.degrees(math.atan2(z, d))
        return max(-1.0, min(1.0, (self.gpa - ang) / self.gs_fs))  # below: fly up, +


class Plane:
    def __init__(self, x, y, trk, z, tas_kt, wind_cross_kt=0.0, bank_max=None,
                 roll_rate=5.0, gust_kt=0.0, seed=0, bank_lag_s=0.7, trk_gain=1.0):
        self.bank_lag_s, self.trk_gain = bank_lag_s, trk_gain
        self.rnd = random.Random(seed)
        self.gust_sd, self.gust = gust_kt * KT_TO_FPS, 0.0
        self.x, self.y, self.z = x, y, z
        self.hdg = trk                                     # deg from the course, left +
        self.tas = tas_kt * KT_TO_FPS
        self.wind = wind_cross_kt * KT_TO_FPS              # blowing toward +y
        self.bank = 0.0
        self.roll_cmd = 0.0
        self.bank_max = bank_limit(tas_kt) if bank_max is None else bank_max
        self.roll_rate = roll_rate
        self.vs = 0.0
        self.vs_cmd_f = 0.0

    @property
    def gs_fps(self):
        vx = self.tas * math.cos(math.radians(self.hdg))
        vy = self.tas * math.sin(math.radians(self.hdg)) + self.wind
        return math.hypot(vx, vy)

    @property
    def track(self):
        vx = self.tas * math.cos(math.radians(self.hdg))
        vy = self.tas * math.sin(math.radians(self.hdg)) + self.wind
        return math.degrees(math.atan2(vy, vx))

    def step(self, trk_cmd, vs_cmd=None):
        want = max(-self.bank_max, min(self.bank_max, self.trk_gain * wrap180(trk_cmd - self.track)))
        step = self.roll_rate * DT
        self.roll_cmd += max(-step, min(step, want - self.roll_cmd))
        self.bank += (self.roll_cmd - self.bank) * DT / self.bank_lag_s
        # A bank to the left (positive here) turns toward +y.
        self.hdg += math.degrees(G * math.tan(math.radians(self.bank)) / self.tas) * DT
        # A lateral gust: first-order noise, 4 s correlation.
        a = DT / GUST_TAU_S
        self.gust += -a * self.gust + self.gust_sd * math.sqrt(2 * a) * self.rnd.gauss(0, 1)
        vx = self.tas * math.cos(math.radians(self.hdg))
        vy = self.tas * math.sin(math.radians(self.hdg)) + self.wind + self.gust
        self.x += vx * DT
        self.y += vy * DT
        if vs_cmd is not None:
            # 0.1 g on the commanded rate, then a 2.5 s response
            lim = 0.1 * G * 60.0 * DT
            self.vs_cmd_f += max(-lim, min(lim, vs_cmd - self.vs_cmd_f))
            self.vs += (self.vs_cmd_f - self.vs) * DT / 2.5
        self.z += self.vs / 60.0 * DT


# -- the lateral laws ---------------------------------------------------------

def law_vor(cdi, gs_fps, d_est_ft, faf_passed):
    dev = -cdi * 10.0                                  # VORNAV1: 10 deg full scale
    return -max(-45.0, min(45.0, 3.0 * dev))           # intercept, toward the course


def make_angular(k):
    def law(cdi, gs_fps, d_est_ft, faf_passed):
        return max(-45.0, min(45.0, k * cdi))          # deg of intercept per unit of needle
    return law


def make_distance(half_w, t_far=20.0, t_near=12.0):
    def law(cdi, gs_fps, d_est_ft, faf_passed):
        xtk = cdi * math.tan(math.radians(half_w)) * d_est_ft   # ft left of course, +
        t = t_near if faf_passed else t_far
        return max(-45.0, min(45.0, math.degrees(math.atan2(xtk, gs_fps * t))))
    return law


def lat_captures(cdi, cut_deg, gs_fps, d_est_ft, half_w, plane):
    """Capture with a lead: the needle off its peg, closing, and the
    cross-track inside the turn's lead from the cut at 15 deg of bank. With
    no distance, at 2/3 of full scale, closing."""
    if abs(cdi) >= 0.95:
        return False
    closing = cdi * cut_deg < 0 or abs(cdi) < 0.05
    if not closing:
        return False
    if d_est_ft is None:
        return abs(cdi) <= 0.67
    xtk = abs(cdi) * math.tan(math.radians(half_w)) * d_est_ft
    r = gs_fps ** 2 / (G * math.tan(math.radians(min(15.0, plane.bank_max))))
    lead = r * (1 - math.cos(math.radians(abs(cut_deg)))) + gs_fps * 15.0 / 5.0 / 2.0 * math.sin(math.radians(abs(cut_deg)))
    return xtk <= lead


def fly_lateral(law, radio, start_nm=9.0, offset_nm=1.2, cut=30.0, tas=100.0, wind=0.0,
                d_err=0.0, faf_nm=5.0, end_nm=0.2, use_distance=True, ant_assumed=None,
                gust_kt=0.0, seed=0, delay_s=NEEDLE_DELAY_S, plane=None):
    """From start_nm before the threshold, offset_nm left, cutting the course
    at ``cut`` deg, armed; captures, then tracks to end_nm. The needle the
    law reads is ``delay_s`` old. Returns the metrics and the trace."""
    p = Plane(-start_nm * FT_PER_NM, offset_nm * FT_PER_NM, -cut, 0.0, tas, wind,
              gust_kt=gust_kt, seed=seed, **(plane or {}))
    ant = radio.ant_ft if ant_assumed is None else ant_assumed
    # The width the law believes follows from the antenna it believes.
    half_w_law = max(1.5, min(3.0, math.degrees(math.atan2(350.0, ant))))
    captured, t, trace = False, 0.0, []
    peak_past, rms, n = 0.0, 0.0, 0
    near = {"worst": 0.0, "bank2": 0.0, "n": 0, "rev": 0, "last": 0}
    seen = []
    trk_cmd = -cut
    while p.x < -end_nm * FT_PER_NM and t < 1500:
        seen.append(radio.cdi(p.x, p.y))
        cdi = seen[max(0, len(seen) - 1 - int(round(delay_s / DT)))]
        d_law = ant - p.x          # the distance the law believes: ``ant`` may be assumed
        d_est = d_law * (1.0 + d_err) if use_distance else None
        if not captured:
            captured = lat_captures(cdi, wrap180(p.track), p.gs_fps, d_est, half_w_law, p)
        if captured:
            # The law's intercept is + left of the course; the track toward
            # the course is to the right, -y.
            trk_cmd = -law(cdi, p.gs_fps, d_est if d_est else 0.0, p.x > -faf_nm * FT_PER_NM)
            true_cdi = seen[-1]
            if true_cdi * offset_nm < 0 and p.x < -faf_nm * FT_PER_NM:
                peak_past = max(peak_past, abs(true_cdi))
            if p.x > -faf_nm * FT_PER_NM:
                rms += true_cdi * true_cdi
                n += 1
            if p.x > -1.5 * FT_PER_NM:
                near["worst"] = max(near["worst"], abs(true_cdi))
                near["bank2"] += p.bank * p.bank
                near["n"] += 1
                sgn = 1 if p.bank > 2.0 else (-1 if p.bank < -2.0 else 0)
                if sgn and near["last"] and sgn != near["last"]:
                    near["rev"] += 1
                if sgn:
                    near["last"] = sgn
        p.step(trk_cmd)
        trace.append((t, p.x / FT_PER_NM, p.y, seen[-1], p.bank))
        t += DT
    return {
        "captured": captured,
        "overshoot": peak_past,
        "rms_inside_faf": math.sqrt(rms / n) if n else float("nan"),
        "worst_last": near["worst"],
        "bank_rms_last": math.sqrt(near["bank2"] / near["n"]) if near["n"] else float("nan"),
        "rev_last": near["rev"],
    }, trace


def p95(vals):
    vals = sorted(vals)
    return vals[min(len(vals) - 1, int(math.ceil(0.95 * len(vals))) - 1)]


def fly_seeds(law, radio, seeds=40, **kw):
    """The 95th percentile of each metric over ``seeds`` gust seeds."""
    ms = [fly_lateral(law, radio, seed=s, **kw)[0] for s in range(seeds)]
    out = {k: p95([m[k] for m in ms]) for k in ("overshoot", "rms_inside_faf", "worst_last",
                                                 "bank_rms_last", "rev_last")}
    out["captured"] = all(m["captured"] for m in ms)
    return out


def sign_check():
    """The needle's sense: left of the course it reads + (fly right), below
    the path GSI reads + (fly up)."""
    r = Radio()
    assert r.cdi(-5 * FT_PER_NM, 500.0) > 0
    assert r.gsi(-5 * FT_PER_NM, 500.0) > 0


# -- the vertical law ---------------------------------------------------------

def fly_vertical(radio, start_nm=7.0, alt_ft=2000.0, tas=100.0, d_err=0.0, tau_v=6.0,
                 from_above=False, use_distance=True):
    """Level at alt_ft above the threshold, on the localizer, GS armed; the
    capture starts when the height to go is under the descent rate's worth
    of the capture lead; then tracks to 200 ft. Returns metrics."""
    p = Plane(-start_nm * FT_PER_NM, 0.0, 0.0, alt_ft, tas)
    captured, t = False, 0.0
    past, rms, n, worst = 0.0, 0.0, 0, 0.0
    gpa = math.radians(radio.gpa)
    while p.z > 200.0 and p.x < 0 and t < 1200:
        gsi = radio.gsi(p.x, p.z)
        d_true = radio.gs_ft - p.x
        d_est = d_true * (1.0 + d_err)
        ff = -p.gs_fps * math.tan(gpa) * 60.0              # fpm on the path
        h_err = gsi * math.radians(radio.gs_fs) * d_est    # ft below the path, +
        if not captured:
            lead_ft = abs(ff) / 60.0 * 5.0                  # 5 s of the path's rate
            if from_above:
                captured = gsi > -0.2                      # descending onto it
            else:
                captured = gsi < 0.95 and h_err < lead_ft  # the path about to meet us
            vs_cmd = -1000.0 if from_above else 0.0
        if captured:
            vs_cmd = ff + h_err / tau_v * 60.0
            vs_cmd = max(ff - 500.0, min(ff + 500.0, vs_cmd))
            if gsi < 0:
                past = max(past, -gsi)
            rms += gsi * gsi
            n += 1
            if p.z < 1000:
                worst = max(worst, abs(gsi))
        p.step(0.0, vs_cmd)
        t += DT
    return {"captured": captured, "overshoot": past,
            "rms": math.sqrt(rms / n) if n else float("nan"),
            "worst_below_1000": worst}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plot", action="store_true")
    args = ap.parse_args()
    here = os.path.dirname(os.path.abspath(__file__))
    sign_check()
    radio = Radio()
    lines = ["# APRILS1 approach study: results", "",
             "Written by `approach_sim.py`. Needle units: full scale = 1.0 (2.5 dots).", ""]

    laws_ = [("vor: VORNAV1 as built", law_vor),
             ("angular: 15 deg per full scale", make_angular(15.0)),
             ("distance: T 20 s, 12 s inside the FAF", make_distance(radio.half_w)),
             ("distance: T 20 s, 8 s inside the FAF", make_distance(radio.half_w, t_near=8.0)),
             ("distance: T 20 s, 16 s inside the FAF", make_distance(radio.half_w, t_near=16.0))]
    cases = [
        ("calm, 30 deg cut, 100 KTAS", {}),
        ("gusts 3 kt sd", {"gust_kt": 3.0}),
        ("gusts 3 kt, 20 kt crosswind", {"gust_kt": 3.0, "wind": 20.0}),
        ("gusts 3 kt, 130 KTAS", {"gust_kt": 3.0, "tas": 130.0}),
        ("gusts 3 kt, needle 1.0 s late", {"gust_kt": 3.0, "delay_s": 1.0}),
        ("gusts 3 kt, beam bend 0.1 full scale", {"gust_kt": 3.0, "_radio": Radio(bend=0.1)}),
        ("gusts 3 kt, slow inner loop: bank lag 1.5 s, 0.5 deg per deg",
         {"gust_kt": 3.0, "plane": {"bank_lag_s": 1.5, "trk_gain": 0.5}}),
        ("gusts 3 kt, slow inner loop, needle 1.0 s late",
         {"gust_kt": 3.0, "delay_s": 1.0, "plane": {"bank_lag_s": 1.5, "trk_gain": 0.5}}),
        ("45 deg cut, gusts 3 kt", {"gust_kt": 3.0, "cut": 45.0}),
        ("90 deg cut at 7 nm, 0.6 nm off, gusts 3 kt", {"gust_kt": 3.0, "cut": 90.0,
                                                          "start_nm": 7.0, "offset_nm": 0.6}),
    ]
    lines += ["## Lateral: three laws, 95th percentile of 40 gust seeds", "",
              "Overshoot is past the centre at the capture, outside the FAF. RMS is the needle "
              "inside the FAF (5 nm). The last three columns are from 1.5 nm to 0.2 nm: the worst "
              "needle, the RMS bank and the count of bank reversals past 2 deg. The law reads "
              "the needle 0.5 s late unless the case says otherwise.", "",
              "| Case | Law | Captured | Overshoot | RMS inside FAF | Worst, last 1.3 nm | "
              "Bank RMS, deg | Reversals |",
              "|---|---|---|---|---|---|---|---|"]
    traces = {}
    for cname, kw in cases:
        for lname, law in laws_:
            kw2 = dict(kw)
            r = kw2.pop("_radio", radio)
            seeds = 1 if not kw2.get("gust_kt") else 40
            m = fly_seeds(law, r, seeds=seeds, **kw2)
            lines.append("| {} | {} | {} | {:.2f} | {:.3f} | {:.2f} | {:.1f} | {} |".format(
                cname, lname, m["captured"], m["overshoot"], m["rms_inside_faf"],
                m["worst_last"], m["bank_rms_last"], m["rev_last"]))
            if cname == "gusts 3 kt sd":
                traces[lname] = fly_lateral(law, r, seed=1, **kw2)[1]
    lines.append("")

    lines += ["## Lateral, the distance law: how wrong may the distance be", "",
              "| Case | Overshoot | RMS inside FAF | Worst, last 1.3 nm | Bank RMS | Reversals |",
              "|---|---|---|---|---|---|"]
    dl = make_distance(radio.half_w)
    for cname, kw in [
        ("distance right", {}),
        ("distance 40% long", {"d_err": 0.4}),
        ("distance 40% short", {"d_err": -0.4}),
        ("antenna taken as 7,000 ft, is 11,000 ft", {"ant_assumed": 7000.0,
                                                      "_radio": Radio(ant_ft=11000.0)}),
        ("antenna taken as 7,000 ft, is 4,000 ft", {"ant_assumed": 7000.0,
                                                     "_radio": Radio(ant_ft=4000.0)}),
        ("no distance: captures at 2/3 scale, then angular 15", {"use_distance": False,
                                                                  "_law": make_angular(15.0)}),
    ]:
        kw2 = dict(kw, gust_kt=3.0)
        r = kw2.pop("_radio", radio)
        law = kw2.pop("_law", dl)
        m = fly_seeds(law, r, **kw2)
        lines.append("| {} | {:.2f} | {:.3f} | {:.2f} | {:.1f} | {} |".format(
            cname, m["overshoot"], m["rms_inside_faf"], m["worst_last"], m["bank_rms_last"],
            m["rev_last"]))
    lines.append("")

    lines += ["## Vertical: GS from below, level at 2,000 ft above the threshold", "",
              "| Case | Captured | Overshoot below centre | RMS | Worst below 1,000 ft |",
              "|---|---|---|---|---|"]
    for name, kw in [("100 KTAS, tau 6 s", {}), ("130 KTAS", {"tas": 130.0}),
                     ("distance 40% long", {"d_err": 0.4}), ("distance 40% short", {"d_err": -0.4}),
                     ("tau 3 s", {"tau_v": 3.0}), ("tau 10 s", {"tau_v": 10.0})]:
        m = fly_vertical(radio, **kw)
        lines.append("| {} | {} | {:.2f} | {:.3f} | {:.2f} |".format(
            name, m["captured"], m["overshoot"], m["rms"], m["worst_below_1000"]))
    lines.append("")
    with open(os.path.join(here, "results.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))

    if args.plot:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
        for name, tr in traces.items():
            ax[0].plot([r[1] for r in tr], [r[3] for r in tr], label=name)
            ax[1].plot([r[1] for r in tr], [r[4] for r in tr], label=name)
        ax[0].set_ylabel("CDI (full scale 1.0)")
        ax[1].set_ylabel("bank, deg")
        ax[1].set_xlabel("nm from the threshold")
        ax[0].axvline(-5.0, color="grey", lw=0.5)
        ax[0].legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(os.path.join(here, "lateral_laws.png"), dpi=100)


if __name__ == "__main__":
    main()
