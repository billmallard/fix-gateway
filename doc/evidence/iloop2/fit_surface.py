#  SPDX-License-Identifier: GPL-2.0-or-later
"""ILOOP2: the surface half of ATTSIM1's SR22, fitted to X-Plane's servo entry.

ATTSIM1's model (``tests/sr22_model.py``) flies a commanded attitude with
X-Plane's servos on. Our core drives the surfaces, so CI needs the attitude
from a surface: a short period in pitch and a roll mode. Both are fitted
here to ATTPROBE1's flight 2 (``doc/evidence/attprobe1/flight2``), the
``servo2`` step: X-Plane's servos off, ``override_autopilot`` set, the probe's
own attitude loop and open-loop pulses on ``servo_pitch_ratio`` and
``servo_roll_ratio``, at 137 to 148 KIAS, read at 20 Hz.

The model, per axis, with V the true airspeed and V0 = 70 m/s::

    dq/dt = (V/V0)**2 * (M_ALPHA * alpha + M_DE * de + M_0) + (V/V0) * M_Q * q
    dp/dt = (V/V0)**2 * (L_DA * da + L_0) + (V/V0) * L_P * p

alpha is the pitch less the flight path angle, deg; q and p are the body
rates, deg/s; de and da are X-Plane's total pitch and roll ratios (yoke plus
servo, XPB-036). M_0 and L_0 are the trim the pilot left: the fixture sets
them so that the airplane is trimmed where a test starts it.

    python doc/evidence/iloop2/fit_surface.py

prints the coefficients, the fit's r-squared, and a check: each 3 s window
of the step flown open loop from its recorded start on the recorded ratios,
against the recorded pitch and bank at its end.
"""
import gzip
import json
import math
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TRUTH = os.path.join(HERE, "..", "attprobe1", "flight2", "truth.jsonl.gz")
V0 = 70.0
G = 9.80665


def load():
    rows = [json.loads(line) for line in gzip.open(TRUTH)]
    s = [x for x in rows if x.get("step") == "servo2"]
    a = {k: np.array([x[k] for x in s]) for k in
         ("t", "pitch", "roll", "q", "p", "tas_ms", "vy_ms", "total_p", "total_r")}
    a["gamma"] = np.degrees(np.arcsin(a["vy_ms"] / a["tas_ms"]))
    a["alpha"] = a["pitch"] - a["gamma"]
    return a


def fit(a):
    t, v = a["t"], a["tas_ms"]
    w, u = (v / V0) ** 2, v / V0
    qd, pd = np.gradient(a["q"], t), np.gradient(a["p"], t)
    pitch = np.vstack([w * a["alpha"], w * a["total_p"], w, u * a["q"]]).T
    roll = np.vstack([w * a["total_r"], w, u * a["p"]]).T
    out = {}
    for name, A, y, keys in (("pitch", pitch, qd, ("M_ALPHA", "M_DE", "M_0", "M_Q")),
                             ("roll", roll, pd, ("L_DA", "L_0", "L_P"))):
        c = np.linalg.lstsq(A, y, rcond=None)[0]
        r2 = 1.0 - np.sum((y - A @ c) ** 2) / np.sum((y - y.mean()) ** 2)
        out.update(dict(zip(keys, c)))
        out[name + "_r2"] = r2
    return out


def check(a, c, window=3.0):
    """Each window flown open loop on the recorded ratios: the pitch and
    bank at its end against the recording."""
    t = a["t"]
    errs = []
    i = 0
    while True:
        j = int(np.searchsorted(t, t[i] + window))
        if j >= len(t):
            break
        th, q, phi, p = a["pitch"][i], a["q"][i], a["roll"][i], a["p"][i]
        gam = math.radians(a["gamma"][i])
        for k in range(i, j):
            h = t[k + 1] - t[k]
            v = a["tas_ms"][k]
            w, u = (v / V0) ** 2, v / V0
            alpha = th - math.degrees(gam)
            q += (w * (c["M_ALPHA"] * alpha + c["M_DE"] * a["total_p"][k] + c["M_0"])
                  + u * c["M_Q"] * q) * h
            p += (w * (c["L_DA"] * a["total_r"][k] + c["L_0"]) + u * c["L_P"] * p) * h
            th += q * h
            phi += p * h
            # The flight path, from ATTSIM1's lift (tests/sr22_model.py).
            n = 0.002374 * v * v * math.radians(alpha + 3.95)
            gam += G / v * (n * math.cos(math.radians(phi)) - math.cos(gam)) * h
        errs.append((th - a["pitch"][j], phi - a["roll"][j]))
        i = j
    return np.array(errs)


def main():
    a = load()
    c = fit(a)
    for k in ("M_ALPHA", "M_DE", "M_0", "M_Q", "pitch_r2", "L_DA", "L_0", "L_P", "roll_r2"):
        print("%-8s %10.4f" % (k, c[k]))
    e = check(a, c)
    print("3 s windows, open loop: %d; pitch error at the end: median %.2f deg, worst %.2f; "
          "bank: median %.2f, worst %.2f" % (
              len(e), np.median(np.abs(e[:, 0])), np.max(np.abs(e[:, 0])),
              np.median(np.abs(e[:, 1])), np.max(np.abs(e[:, 1]))))
    print("ratio range: pitch %.3f to %.3f, roll %.3f to %.3f; KTAS %.0f to %.0f" % (
        a["total_p"].min(), a["total_p"].max(), a["total_r"].min(), a["total_r"].max(),
        a["tas_ms"].min() / 0.514444, a["tas_ms"].max() / 0.514444))


if __name__ == "__main__":
    main()
