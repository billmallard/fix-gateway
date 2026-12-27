#!/usr/bin/env python3
"""ATTSIM1: derive the constants of tests/sr22_model.py from the recordings.

    python3 fit.py

reads ATTPROBE1's flight 1 and ATTX1's flight (truth at 20 Hz, X-Plane's own
datarefs) and prints each constant with the data it came from. Needs numpy;
the model itself does not.
"""

import gzip
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

from tests import sr22_model as m  # noqa: E402

G = 9.80665
KT = 0.514444
PROBE = os.path.join(HERE, "..", "attprobe1", "flight1", "truth.jsonl.gz")
ATTX1 = os.path.join(HERE, "..", "attx1", "flight", "truth.jsonl.gz")


def load(path):
    return [r for r in (json.loads(line) for line in gzip.open(path))
            if r.get("pitch") is not None and not r.get("paused")]


def phase(rows, step, ph=None):
    return [r for r in rows if r.get("step") == step and (ph is None or r.get("phase") == ph)]


def smooth(x, k=21):
    return np.convolve(x, np.ones(k) / k, mode="same")


# --------------------------------------------------------------------------
# Lift and drag: a regression over every servos-on sample of both flights
# --------------------------------------------------------------------------
def lift_and_drag(flights):
    cols = []
    for rows in flights:
        t = np.array([r["t"] for r in rows])
        v = smooth(np.array([r["tas_ms"] for r in rows]))
        gam = smooth(np.arcsin(np.clip([r["vy_ms"] / r["tas_ms"] for r in rows], -1, 1)))
        th = np.radians([r["pitch"] for r in rows])
        ph = np.radians([r["roll"] for r in rows])
        ias = np.array([r["ias"] for r in rows])
        vd, gd = np.gradient(v, t), np.gradient(gam, t)
        n = np.cos(gam) / np.cos(ph) + v * gd / G        # the load factor flown
        i = np.arange(len(t))
        sel = (np.array([r["servos"] == 1.0 for r in rows]) & (np.abs(np.degrees(ph)) < 35)
               & (i > 30) & (i < len(t) - 30) & (ias > 110))
        cols.append((v[sel], gam[sel], vd[sel], n[sel], (th - gam)[sel], v[sel] / KT / ias[sel]))
    v, gam, vd, n, alpha, ratio = (np.concatenate(c) for c in zip(*cols))
    a = np.c_[v ** 2 * alpha, -v ** 2]
    k, ka0 = np.linalg.lstsq(a, n, rcond=None)[0]
    lift_rms = float((n - a @ [k, ka0]).std())
    y = vd + G * np.sin(gam)
    b = np.c_[1 / v, -v ** 2, -n ** 2 / v ** 2]
    thrust, parasite, induced = np.linalg.lstsq(b, y, rcond=None)[0]
    drag_rms = float((y - b @ [thrust, parasite, induced]).std())
    return {"LIFT_K": k, "ALPHA0_DEG": math.degrees(ka0 / k), "lift_rms_n": lift_rms,
            "THRUST_A": thrust, "DRAG_B": parasite, "DRAG_C": induced,
            "accel_rms_mps2": drag_rms, "TAS_PER_IAS": float(np.median(ratio)), "samples": len(v)}


# --------------------------------------------------------------------------
# The attitude: first-order lags with a delay, on ATTPROBE1's steps
# --------------------------------------------------------------------------
def lag_error(segs, key, cmd_key, tau, delay, past=0.0):
    err = 0.0
    for rs in segs:
        x = rs[0][key]
        lag = int(round(delay / 0.05))
        for i in range(1, len(rs)):
            dt = rs[i]["t"] - rs[i - 1]["t"]
            c = rs[max(0, i - 1 - lag)][cmd_key]
            x += (c * (1 + past) - x) * (1 - math.exp(-dt / tau))
            err += (x - rs[i][key]) ** 2
    return err


def second_order(segs, wn, zeta, past):
    """The bank on a second-order lag: (rms error, [peak model less peak
    recorded] per segment)."""
    sq, n, peaks = 0.0, 0, []
    for rs in segs:
        x, v, top = rs[0]["roll"], 0.0, 0.0
        for i in range(1, len(rs)):
            h = (rs[i]["t"] - rs[i - 1]["t"]) / 4
            for _ in range(4):
                v += (wn * wn * (rs[i - 1]["fd_r"] * (1 + past) - x) - 2 * zeta * wn * v) * h
                x += v * h
            sq, n, top = sq + (x - rs[i]["roll"]) ** 2, n + 1, max(top, abs(x))
        peaks.append(top - max(abs(r["roll"]) for r in rs))
    return math.sqrt(sq / n), peaks


def attitude(probe, attx1):
    pitch = [phase(probe, s, p) for s in ("fd_alt", "fd_vs", "fd_pit") for p in ("up", "down")]
    best = min((lag_error(pitch, "pitch", "fd_p", tau, d), tau, d)
               for tau in np.arange(1.0, 3.5, 0.1) for d in (0.0, 0.1, 0.2, 0.3, 0.4))
    steps = [phase(probe, "fd_both", p) for p in ("right_up", "left_down")]
    turns = [phase(attx1, s) for s in ("hdg_right", "hdg_left")]
    # The cost: the trace's rms plus how far its peaks miss, because the bank
    # past a limit is what a law must be shown.
    cost = []
    for wn in np.arange(0.75, 2.6, 0.25):
        for zeta in np.arange(0.3, 1.01, 0.1):
            for past in (0.0, 0.01, 0.02, 0.03):
                rms, peaks = second_order(steps + turns, wn, zeta, past)
                cost.append((rms + sum(abs(p) for p in peaks) / len(peaks), wn, zeta, past, rms, peaks))
    c = min(cost)
    return {"PITCH_TAU_S": best[1], "delay_s": best[2], "ROLL_WN": c[1], "ROLL_ZETA": c[2],
            "BANK_PAST": c[3], "roll_rms_deg": c[4],
            "roll_peak_misses_deg": " ".join("%+.1f" % p for p in c[5])}


# --------------------------------------------------------------------------
# The trim: replay ATTX1's vertical steps open loop on the model
# --------------------------------------------------------------------------
class Mistrimmed(m.Airframe):
    """The trim tried: the pitch flown falls ``k`` deg off the command per
    kt below the speed the trim holds, which follows the speed on ``tau``."""
    tau, k = 10.0, 0.0

    def _integrate(self, h):
        if not hasattr(self, "trim_v"):
            self.trim_v = self.v
        pitch, bank = self.cmd
        self.cmd = (pitch - self.k * (self.trim_v - self.v) / KT, bank)
        super()._integrate(h)
        self.cmd = (pitch, bank)
        self.trim_v += (self.v - self.trim_v) * (1 - math.exp(-h / self.tau))


def replay(rows, every=1, airframe=m.Airframe):
    """The model flown on the recorded commands from the recorded state:
    rows of (t, pitch model, recorded, IAS model, recorded, rate model,
    recorded geometric, recorded altimeter, bank model, recorded)."""
    r0 = rows[0]
    air = airframe(tas_kt=r0["tas_ms"] / KT, pitch=r0["pitch"], bank=r0["roll"],
                   vs_fpm=r0["vy_ms"] * 196.85, alt_ft=r0["alt"])
    air.command(r0["fd_p"], r0["fd_r"])
    out = []
    for i in range(1, len(rows)):
        air.command(rows[i - 1]["fd_p"], rows[i - 1]["fd_r"])
        air.step(rows[i]["t"] - rows[i - 1]["t"])
        if i % every == 0:
            r = rows[i]
            out.append((r["t"] - r0["t"], air.pitch, r["pitch"], air.ias_kt, r["ias"],
                        air.vs_fpm, r["vy_ms"] * 196.85, r["vs_ind"], air.bank, r["roll"]))
    return np.array(out)


TRIM_STEPS = ("descend_500", "climb_500", "descend_1000")


def trim(attx1):
    segs = [phase(attx1, s) for s in TRIM_STEPS]
    best = None
    for tau in (4.0, 8.0, 12.0, 20.0, 30.0):
        for k in np.arange(0.0, 0.041, 0.004):
            Mistrimmed.tau, Mistrimmed.k = tau, k
            e = sum(float(np.sum((a[:, 1] - a[:, 2]) ** 2))
                    for a in (replay(s, airframe=Mistrimmed) for s in segs))
            if best is None or e < best[0]:
                best = (e, tau, k)
    return {"mistrim_tau_s": best[1], "mistrim_deg_per_kt": best[2]}


def main():
    probe, attx1 = load(PROBE), load(ATTX1)
    found = lift_and_drag([probe, attx1])
    found.update(attitude(probe, attx1))
    for key in ("PITCH_TAU_S", "ROLL_WN", "ROLL_ZETA", "BANK_PAST"):
        setattr(m, key, found[key])
    for key in ("LIFT_K", "ALPHA0_DEG", "THRUST_A", "DRAG_B", "DRAG_C"):
        setattr(m, key, found[key])
    found.update(trim(attx1))
    for key, value in found.items():
        print("%-20s %12s" % (key, value if isinstance(value, str) else "%.6g" % value))
    print("level speed at n = 1: %.1f kt TAS" % next(
        v / KT for v in np.arange(50, 110, 0.1)
        if found["THRUST_A"] / v - found["DRAG_B"] * v * v - found["DRAG_C"] / v / v < 0))


if __name__ == "__main__":
    main()
