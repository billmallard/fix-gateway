#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The tune sequence of our own inner loop (ILOOP3, fix-gateway#754):
#  doc/own_inner_loop.md section 7, for step 3 of the core only, as
#  ATTSEAM1 rescoped it.

"""Fit an airframe from its own response, and set the core's gains from the fit.

The box flies the sequence through the same servo entry it flies the
guidance computer through, so nothing here is X-Plane's or JSBSim's: the
host passes in what it senses and writes out the surfaces asked for. It
starts from nothing but the pilot's trim and three speeds from the
airframe's profile, and needs no gain from anyone:

1. **At the reference speed** (where the pilot trimmed it), hands off: a
   roll 1-2-1 on the aileron, then a pitch 3-2-1-1 on the elevator with
   the core holding the wings level on the roll's fit. Each is flown open
   loop about the trim and followed by the airplane's own free response. A
   response too small to fit is flown again at twice the input.
2. **The fit.** Pitch: a short period with the flight path,
   ``dq/dt = M_alpha alpha + M_q q + M_de de``, ``dalpha/dt = q - Z_alpha alpha``,
   the VSI as a first-order lag of the path, and a drift of the path that
   the surfaces did not cause (an airframe still in its phugoid); roll,
   ``dp/dt = L_p p + L_da da``. Each is an output-error fit (the model flown
   on the recorded surfaces against the recorded rates, attitude and VSI),
   with the surface's delay found on a grid. ``M_alpha`` and ``Z_alpha`` give
   the turn's feed-forward, ``k_turn``.
3. **The gains**, from the fit at the reference speed: the pitch loop in to
   ``PITCH_BAND`` of a step in ``PITCH_SETTLE_S`` with no more overshoot
   than that, the roll loop at ``ROLL_ZETA`` settled in about
   ``ROLL_SETTLE_S``, and each integrator ``*_TI_S`` slower. With them the
   core holds the airplane from here on.
4. **At the second speed** (about Vy), reached by pitch alone on the new
   gains, the inputs and the fits again, each with the core holding the
   other axis. Normalised by dynamic pressure, they say how far the
   schedule ``s = (v_ref / IAS)^2`` holds.
5. **The clamp on ``s``** (AERO 10): from the gain margin of the pitch loop
   at the fastest speed flown, with the fitted delay, so that a pitot
   reading low cannot take away more than half of it (6 dB).
6. A hold on the final gains, and it lets go, at Vy: the guidance computer
   takes it from there. About 3 to 4 minutes in all, as ArduPlane's
   AUTOTUNE took on the SR22 (3.9 minutes, AFC8b).

``TuneSequence.step(x, dt)`` takes the host's sensors (the box's ``link.v``:
``pitch``, ``roll``, ``q``, ``p`` in deg and deg/s, ``ias`` in kt, ``tas_ms``,
``alt`` in ft, ``vs`` in fpm, ``yoke_p``, ``yoke_r``) and the step on the
simulator's clock, and returns the surfaces ``(de, da)`` in travel about the
trim, or ``None`` once it has let go. ``result`` holds the outcome: the
gains (``params``), each fit, and why it stopped.

Simulator only (doc/own_inner_loop.md section 7): tuning a real aircraft
comes after FGCDISC and needs a safety pilot.
"""

import math
import threading

import numpy as np

KT_MPS = 0.514444
FPM_PER_MPS = 196.850
G = 9.80665

# The targets (doc/own_inner_loop.md section 7). They are the method's, the
# same for every airframe; only the fit changes between them.
PITCH_SETTLE_S = 1.0        # the pitch loop: in to PITCH_BAND of a step in about 1 s,
PITCH_BAND = 0.05           # with no more overshoot than that (critically damped)
PITCH_ZETA = 0.7            # the short period's own pair, inside that response
ROLL_SETTLE_S = 2.0         # the roll loop, in to 2% in about 2 s
ROLL_ZETA = 0.8             # 1.5% overshoot
PITCH_TI_S = 4.0            # the integrators: slower than the loop, so that they
ROLL_TI_S = 50.0            # only trim it (ILOOP2's tuned ratio, kept)
GM_SHARE = 0.5              # a low pitot may take at most half the gain margin (6 dB)

# The inputs, amplitude in travel. Pitch: a 3-2-1-1 of unit PITCH_DT_S,
# with PITCH_FREE_S of free response, long enough for the path to show.
# Roll: a 1-2-1 of unit ROLL_DT_S, which leaves the bank about where it
# found it, and a short free response, because the roll mode is quick and
# an airframe left hands off rolls away (X-Plane's SR22 at 1.5 deg/s, t1).
PITCH_DT_S, ROLL_DT_S = 0.4, 0.5
PITCH_AMP0, ROLL_AMP0, AMP_MAX = 0.03, 0.06, 0.24
PITCH_Q_ENOUGH = 3.0        # deg/s peak: a response big enough to fit
ROLL_P_ENOUGH = 4.0
PITCH_FREE_S, ROLL_FREE_S = 6.0, 2.0
SETTLE_S = 2.0
HOLD_S = 6.0                # the core holds the airplane this long between inputs

# Guards: the sequence stops (and lets go, or holds on the gains it has) past these.
GUARD_PITCH_DEG = 12.0      # off the pitch it started each input at
GUARD_BANK_DEG = 30.0
HANDS = 0.05                # a yoke this far off centre: the pilot has taken it

# The transit to the second speed: pitch alone, at the core's gains.
# The pitch follows the speed's error, and its integral, so that the phugoid
# is damped: with the pitch held, dV/dt is about -g dtheta (0.33 kt/s per
# deg), which puts the speed loop at 0.15 rad/s and damping 0.9 whatever the
# airframe's drag. An integral alone (session t2) left X-Plane's SR22
# swinging 89 to 111 KIAS every 32 s, undamped.
TRANSIT_KV = 0.8            # deg of pitch per kt off the speed asked
TRANSIT_KI = 0.07           # deg/s of pitch per kt
TRANSIT_RATE = 1.5          # deg/s at most
TRANSIT_PITCH = (-8.0, 13.0)
TRANSIT_S = 150.0           # longest
SPEED_BAND_KT = 2.0
STEADY_S = 8.0

DELAYS = tuple(range(0, 11))    # samples of surface delay tried, at the host's step
MIN_R2 = 0.8
GAINS = ("k_t", "k_q", "k_ti", "k_turn", "k_phi", "k_p", "k_pi")


class Sample:
    __slots__ = ("t", "theta", "phi", "q", "p", "ias", "tas", "vs", "de", "da")

    def __init__(self, t, x, de, da):
        self.t = t
        self.theta, self.phi = x["pitch"], x["roll"]
        self.q, self.p = x["q"], x["p"]
        self.ias, self.tas = x["ias"], x["tas_ms"] / KT_MPS
        self.vs = x["vs"]
        self.de, self.da = de, da


def _arrays(samples):
    return {k: np.array([getattr(s, k) for s in samples], dtype=float) for k in Sample.__slots__}


def _steps(t, unit, amp, pattern):
    k = t / unit
    if k < 0:
        return 0.0
    end = 0
    for n, sign in pattern:
        end += n
        if k < end:
            return sign * amp
    return None


def doublet_3211(t, unit, amp):
    """The 3-2-1-1 input at ``t`` s from its start, or None once over."""
    return _steps(t, unit, amp, ((3, 1), (2, -1), (1, 1), (1, -1)))


def doublet_121(t, unit, amp):
    """The 1-2-1 input at ``t`` s from its start, or None once over: no net
    area, so the rate it leaves is the airframe's own."""
    return _steps(t, unit, amp, ((1, 1), (2, -1), (1, 1)))


# ----------------------------------------------------------------------
# The fit
# ----------------------------------------------------------------------
def _lm(resid, p0, iters=60):
    """Levenberg-Marquardt on ``resid(p)``, a numerical Jacobian."""
    p = np.array(p0, dtype=float)
    r = resid(p)
    cost, lam = r @ r, 1e-3
    for _ in range(iters):
        J = np.empty((r.size, p.size))
        for i in range(p.size):
            h = 1e-4 * max(abs(p[i]), 1e-2)
            dp = p.copy()
            dp[i] += h
            J[:, i] = (resid(dp) - r) / h
        A, g = J.T @ J, J.T @ r
        better = False
        while lam < 1e10:
            try:
                step = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), -g)
            except np.linalg.LinAlgError:
                lam *= 10
                continue
            r2 = resid(p + step)
            c2 = r2 @ r2
            if np.isfinite(c2) and c2 < cost:
                better = cost - c2 > 1e-9 * cost
                p, r, cost = p + step, r2, c2
                lam = max(lam / 3, 1e-9)
                break
            lam *= 4
        if not better:
            break
    return p, cost


def _delayed(u, k):
    return np.concatenate([np.full(k, u[0]), u[:-k]]) if k else u


def _r2(y, fit):
    ss = np.sum((y - y.mean()) ** 2)
    return 1.0 - np.sum((y - fit) ** 2) / ss if ss > 0 else 0.0


def _sim_pitch(c, de, dt, v_fpm, q_0=0.0):
    """The pitch model flown on ``de`` (deviations from the start) from the
    pitch rate ``q_0``: q itself, and theta and the VSI as deviations. ``d_0
    + d_1 t`` is a drift of the flight path that the surfaces did not cause:
    an airframe that starts in its phugoid, its speed still moving its
    lift."""
    m_a, m_q, m_d, z_a, tau_v, m_0, a_0, d_0, d_1 = c
    n = de.size
    q = np.full(n, float(q_0))
    th = np.zeros(n)
    vs = np.zeros(n)
    a, qq, t, v, tt = a_0, float(q_0), 0.0, 0.0, 0.0
    tau_v = max(tau_v, 0.02)
    for i in range(1, n):
        h = dt[i]
        tt += h
        qd = m_a * a + m_q * qq + m_d * de[i] + m_0
        ad = qq - z_a * a - (d_0 + d_1 * tt)
        qq += qd * h
        a += ad * h
        t += q[i - 1] * h
        gamma = math.radians(t - a)
        v += (v_fpm * gamma - v) * (h / tau_v)
        q[i], th[i], vs[i] = qq, t, v
    return q, th, vs


def fit_pitch(samples):
    """The short period with the flight path, from one input and its free
    response: a dict of the coefficients at the speed flown (deg, s, travel),
    the delay, the VSI's lag, each output's r-squared, and the speed."""
    a = _arrays(samples)
    t = a["t"] - a["t"][0]
    dt = np.diff(t, prepend=t[0])
    # The rate as it is, the attitude and the VSI as moved since the start:
    # an airframe already pitching (or rolling, below) keeps its rate in the
    # attitude it integrates to.
    q, th, vs = a["q"], a["theta"] - a["theta"][0], a["vs"] - a["vs"][0]
    de = a["de"] - a["de"][0]
    v_fpm = float(np.mean(a["tas"])) * KT_MPS * FPM_PER_MPS
    sq, st, sv = (max(float(np.std(y)), f) for y, f in ((q, 0.3), (th, 0.2), (vs, 20.0)))
    # A start: the equation error, alpha from the pitch less the VSI's path.
    qd = np.gradient(a["q"], t)
    alpha = th - np.degrees(vs / v_fpm)
    A = np.vstack([alpha, de, q, np.ones_like(q)]).T
    m_a, m_d, m_q, _m0 = np.linalg.lstsq(A, qd, rcond=None)[0]
    if not (m_a < 0 and m_d > 0 and m_q < 0):
        m_a, m_q = -10.0, -3.0
        m_d = max(float(np.max(np.abs(qd))) / max(float(np.max(np.abs(de))), 1e-3), 1.0)
    best = None
    for k in DELAYS:
        u = _delayed(de, k)

        def resid(c):
            sq_, st_, sv_ = _sim_pitch(c, u, dt, v_fpm, q[0])
            return np.concatenate([(sq_ - q) / sq, (st_ - th) / st, (sv_ - vs) / sv])
        c, cost = _lm(resid, (m_a, m_q, m_d, 1.5, 0.5, 0.0, 0.0, 0.0, 0.0))
        if best is None or cost < best[1]:
            best = (c, cost, k)
    c, _cost, k = best
    sq_, st_, sv_ = _sim_pitch(c, _delayed(de, k), dt, v_fpm, q[0])
    step = float(np.median(dt[1:]))
    return {"m_alpha": float(c[0]), "m_q": float(c[1]), "m_de": float(c[2]),
            "z_alpha": float(c[3]), "vsi_lag_s": float(max(c[4], 0.02)), "m_0": float(c[5]), "alpha_0": float(c[6]),
            "path_drift": [float(c[7]), float(c[8])],
            "delay_s": k * step, "r2_q": _r2(q, sq_), "r2_theta": _r2(th, st_),
            "r2_vs": _r2(vs, sv_), "ias_kt": float(np.mean(a["ias"])),
            "tas_kt": float(np.mean(a["tas"])), "samples": len(samples)}


def _sim_roll(c, da, dt, p_0=0.0):
    l_p, l_d, l_0 = c
    n = da.size
    p = np.full(n, float(p_0))
    ph = np.zeros(n)
    pp, f = float(p_0), 0.0
    for i in range(1, n):
        h = dt[i]
        f += pp * h
        pp += (l_p * pp + l_d * da[i] + l_0) * h
        p[i], ph[i] = pp, f
    return p, ph


def fit_roll(samples):
    """The roll mode, from one input and its free response."""
    a = _arrays(samples)
    t = a["t"] - a["t"][0]
    dt = np.diff(t, prepend=t[0])
    p, ph = a["p"], a["phi"] - a["phi"][0]
    da = a["da"] - a["da"][0]
    sp, sf = max(float(np.std(p)), 0.3), max(float(np.std(ph)), 0.2)
    pd = np.gradient(a["p"], t)
    l_d0 = max(float(np.max(np.abs(pd))) / max(float(np.max(np.abs(da))), 1e-3), 1.0)
    best = None
    for k in DELAYS:
        u = _delayed(da, k)

        def resid(c):
            sp_, sf_ = _sim_roll(c, u, dt, p[0])
            return np.concatenate([(sp_ - p) / sp, (sf_ - ph) / sf])
        c, cost = _lm(resid, (-2.0, l_d0, 0.0))
        if best is None or cost < best[1]:
            best = (c, cost, k)
    c, _cost, k = best
    sp_, sf_ = _sim_roll(c, _delayed(da, k), dt, p[0])
    step = float(np.median(dt[1:]))
    return {"l_p": float(c[0]), "l_da": float(c[1]), "l_0": float(c[2]), "delay_s": k * step,
            "r2_p": _r2(p, sp_), "r2_phi": _r2(ph, sf_), "ias_kt": float(np.mean(a["ias"])),
            "tas_kt": float(np.mean(a["tas"])), "samples": len(samples)}


def at_speed(fit, ias_kt, tas_kt):
    """A fit moved to another speed by dynamic pressure: the moments (and
    the lift) go with IAS squared, the damping terms with IAS squared over
    TAS. What the schedule ``s`` assumes."""
    w = (ias_kt / fit["ias_kt"]) ** 2
    u = w * fit["tas_kt"] / tas_kt
    out = dict(fit, ias_kt=ias_kt, tas_kt=tas_kt)
    for k, f in (("m_alpha", w), ("m_de", w), ("m_0", w), ("m_q", u), ("z_alpha", u),
                 ("l_da", w), ("l_0", w), ("l_p", u)):
        if k in fit:
            out[k] = fit[k] * f
    return out


# ----------------------------------------------------------------------
# The gains
# ----------------------------------------------------------------------
def _pitch_closed(fit, k_t, k_q, k_ti, s=1.0):
    """The pitch loop's linear model, closed on the core's law at schedule
    ``s``, states (alpha, q, theta, de_i): its A matrix and the command's B."""
    m_a, m_q, m_d, z_a = fit["m_alpha"], fit["m_q"], fit["m_de"], fit["z_alpha"]
    kt, kq, ki = s * k_t, s * k_q, s * k_ti
    A = np.array([[-z_a, 1.0, 0.0, 0.0],
                  [m_a, m_q - m_d * kq, -m_d * kt, m_d],
                  [0.0, 1.0, 0.0, 0.0],
                  [0.0, 0.0, -ki, 0.0]])
    B = np.array([0.0, m_d * kt, 0.0, ki])
    return A, B


def pitch_step(fit, k_t, k_q, k_ti, s=1.0, delay_s=0.0, t_end=6.0, h=0.005):
    """The pitch's response to a unit step of its command, on the fit, with
    the core's law at schedule ``s`` acting on the state ``delay_s`` old:
    (times, pitch)."""
    m_a, m_q, m_d, z_a = fit["m_alpha"], fit["m_q"], fit["m_de"], fit["z_alpha"]
    kt, kq, ki = s * k_t, s * k_q, s * k_ti
    n, k = int(t_end / h), int(round(delay_s / h))
    a = q = th = di = 0.0
    seen = [(0.0, 0.0)] * (k + 1)       # (q, theta) as the law sees them
    out = []
    for _ in range(n):
        qs, ts = seen[0]
        de = di + kt * (1.0 - ts) - kq * qs
        a, q, th, di = (a + (q - z_a * a) * h, q + (m_a * a + m_q * q + m_d * de) * h,
                        th + q * h, di + ki * (1.0 - ts) * h)
        seen.append((q, th))
        seen.pop(0)
        out.append(th)
    return np.arange(1, n + 1) * h, np.array(out)


def step_figures(t, y, band=PITCH_BAND):
    """A step response's time in to ``band`` of the step (and staying), its
    90% rise and its overshoot."""
    off = np.where(np.abs(y - 1.0) > band)[0]
    up = np.where(y >= 0.9)[0]
    return {"settle_s": float(t[off[-1]]) if off.size else 0.0,
            "rise90_s": float(t[up[0]]) if up.size else math.inf,
            "overshoot": float(max(y.max() - 1.0, 0.0))}


def pitch_gains(fit, delay_s=0.0, settle_s=PITCH_SETTLE_S, ti_s=PITCH_TI_S):
    """``k_t``, ``k_q``, ``k_ti`` for the pitch loop at the fit's speed, and
    the step response they give: the least pitch gain whose response is in
    to ``PITCH_BAND`` in ``settle_s`` with no more overshoot than that band.

    Over the short period the path barely moves, so alpha follows the pitch,
    and with ``de = -k_t theta - k_q q`` the airframe's own stiffness
    ``-m_alpha`` resists the loop's ``m_de k_t``: only the share
    ``f = m_de k_t / (m_de k_t - m_alpha)`` of a pitch step comes at the
    short period's pace, and the rest as the path follows. So the search is
    on ``f``, the short period damped at ``PITCH_ZETA``, and the integrator
    ``ti_s`` slower than ``k_t``."""
    m_a, m_q, m_d = fit["m_alpha"], fit["m_q"], fit["m_de"]
    best = None
    for f in np.arange(0.40, 0.951, 0.025):
        K = f / (1.0 - f) * -m_a
        w = math.sqrt(K - m_a)
        k_t = K / m_d
        k_q = max((2.0 * PITCH_ZETA * w + m_q) / m_d, 0.0)
        fig = step_figures(*pitch_step(fit, k_t, k_q, k_t / ti_s, 1.0, delay_s))
        fig["share"] = float(f)
        fig["target_met"] = fig["settle_s"] <= settle_s and fig["overshoot"] <= PITCH_BAND
        if fig["target_met"]:
            return k_t, k_q, k_t / ti_s, fig
        if best is None or fig["settle_s"] < best[3]["settle_s"]:
            best = (k_t, k_q, k_t / ti_s, fig)
    return best             # the closest it came; the record says the target was not met


def roll_gains(fit, settle_s=ROLL_SETTLE_S, zeta=ROLL_ZETA, ti_s=ROLL_TI_S):
    """``k_phi``, ``k_p``, ``k_pi``: ``phi'' = L_da (k_phi e - k_p p) + L_p p``,
    at ``zeta`` and in to 2% in ``settle_s``. An airframe that damps its own
    roll more than that needs no ``k_p``, and then ``k_phi`` puts the slower
    of its two real roots at the target's ``zeta w``."""
    w = 4.0 / (zeta * settle_s)
    l_p, l_d = fit["l_p"], fit["l_da"]
    k_p = (2.0 * zeta * w + l_p) / l_d
    if k_p >= 0.0:
        k_phi = w * w / l_d
    else:
        r = zeta * w
        k_p, k_phi = 0.0, r * (-l_p - r) / l_d
    return k_phi, k_p, k_phi / ti_s


def turn_gain(fit):
    """``k_turn``: travel per unit of ``1/cos(bank) - 1`` at ``s`` = 1, the
    elevator that holds the turn's extra lift. In the steady state
    ``m_alpha dalpha + m_de dde = 0``, and ``dalpha = dn / n_alpha`` with
    ``n_alpha = z_alpha V / g`` per radian."""
    v = fit["tas_kt"] * KT_MPS
    n_alpha_deg = fit["z_alpha"] * v / G / math.degrees(1.0)
    if n_alpha_deg <= 0:
        return 0.0
    return max(-fit["m_alpha"] / (fit["m_de"] * n_alpha_deg), 0.0)


def loop_margin(fit, k_t, k_q, k_ti, s=1.0, delay_s=0.0):
    """The pitch loop's gain margin (a factor) and its phase-crossover
    frequency, broken at the elevator, with the delay: the loop
    ``L = s [(k_t + k_ti / jw) theta/de + k_q q/de] e^(-jw delay)``."""
    m_a, m_q, m_d, z_a = fit["m_alpha"], fit["m_q"], fit["m_de"], fit["z_alpha"]
    w = np.logspace(-1, 2.5, 4000)
    jw = 1j * w
    q_de = m_d * (jw + z_a) / ((jw + z_a) * (jw - m_q) - m_a)
    L = s * ((k_t + k_ti / jw) * q_de / jw + k_q * q_de) * np.exp(-jw * delay_s)
    ph = np.unwrap(np.angle(L))
    # The first crossing of -180 deg from above, past any low-frequency wrap.
    for i in range(1, w.size):
        if (ph[i - 1] + math.pi) * (ph[i] + math.pi) <= 0 and ph[i] < ph[i - 1]:
            f = (ph[i - 1] + math.pi) / (ph[i - 1] - ph[i])
            mag = abs(L[i - 1]) + f * (abs(L[i]) - abs(L[i - 1]))
            return 1.0 / mag, float(w[i - 1] + f * (w[i] - w[i - 1]))
    return math.inf, math.nan


def delay_margin(fit, k_t, k_q, k_ti, s=1.0, delay_s=0.0):
    """How much more delay than ``delay_s`` the pitch loop takes before it
    goes unstable: the phase margin over the gain-crossover frequency, s.
    In this loop the rate feedback holds the phase near -90 deg above the
    short period, so the gain margin exists only because of the delay, and
    this is the margin that matters (AERO on #829)."""
    m_a, m_q, m_d, z_a = fit["m_alpha"], fit["m_q"], fit["m_de"], fit["z_alpha"]
    w = np.logspace(-1, 3, 6000)
    jw = 1j * w
    q_de = m_d * (jw + z_a) / ((jw + z_a) * (jw - m_q) - m_a)
    L = s * ((k_t + k_ti / jw) * q_de / jw + k_q * q_de) * np.exp(-jw * delay_s)
    mag = np.abs(L)
    over = np.where(mag >= 1.0)[0]
    if not over.size:
        return math.inf
    i = over[-1]                    # the last crossing of 1, from above
    if i + 1 >= w.size:
        return 0.0
    ph = float(np.angle(L[i]))      # wrapped to (-pi, pi]
    pm = ph + math.pi if ph < 0 else ph - math.pi
    return max(pm, 0.0) / float(w[i])


def closed_poles(fit, k_t, k_q, k_ti, s=1.0):
    A, _B = _pitch_closed(fit, k_t, k_q, k_ti, s)
    return np.linalg.eigvals(A)


def roll_poles(fit, k_phi, k_p, s=1.0):
    A = np.array([[0.0, 1.0], [-fit["l_da"] * s * k_phi, fit["l_p"] - fit["l_da"] * s * k_p]])
    return np.linalg.eigvals(A)


def _poles(poles):
    """The roots, fastest first, each as (real, imaginary), and the damping
    ratio and natural frequency of the fastest pair: the short period or the
    roll mode as the loop closes it."""
    roots = sorted(poles, key=lambda z: z.real)
    pair = [z for z in roots if z.imag > 1e-6]
    if pair:
        z = pair[0]
        zeta, wn = -z.real / abs(z), abs(z)
    else:
        a, b = roots[0], roots[1]
        wn = math.sqrt(a.real * b.real)
        zeta = -(a.real + b.real) / (2 * wn)
    return {"zeta": float(zeta), "wn": float(wn),
            "roots": [[round(float(z.real), 3), round(float(z.imag), 3)] for z in roots]}


def set_gains(fit1, roll1, v_low_kias, v_fast_kias, fit2=None, roll2=None, step_s=0.02):
    """The core's parameters from the fits: the gains from the reference
    speed's (``fit1``, ``roll1``), the clamp on ``s`` from the pitch loop's
    gain margin at ``v_fast_kias``, and a report of what the schedule makes
    of the loops at the other speeds. The loop's delay is the fit's plus a
    step and a half of the host's ``step_s``: the core acts on a frame a step
    after it was sensed, and holds its surface for a step."""
    v_ref = fit1["ias_kt"]
    delay = fit1["delay_s"] + 1.5 * step_s
    k_t, k_q, k_ti, step = pitch_gains(fit1, delay)
    k_phi, k_p, k_pi = roll_gains(roll1)
    k_turn = turn_gain(fit1)
    # The fastest speed, by dynamic pressure from the reference (TAS in proportion).
    fast = at_speed(fit1, v_fast_kias, fit1["tas_kt"] * v_fast_kias / v_ref)
    s_fast = (v_ref / v_fast_kias) ** 2
    gm_fast, w180 = loop_margin(fast, k_t, k_q, k_ti, s_fast, delay)
    s_max_gm = s_fast * GM_SHARE * gm_fast
    s_need = (v_ref / v_low_kias) ** 2
    s_max = min(s_max_gm, s_need)
    report = {"loop_delay_s": delay, "pitch_step": step,
              "gain_margin_v_ref": loop_margin(fit1, k_t, k_q, k_ti, 1.0, delay)[0],
              "gain_margin_fast": gm_fast,
              # More delay than modelled that the loop takes at Vno, on the
              # schedule and at the clamp's end (a pitot reading low there).
              "delay_margin_fast_s": delay_margin(fast, k_t, k_q, k_ti, s_fast, delay),
              "delay_margin_fast_at_s_max_s": delay_margin(fast, k_t, k_q, k_ti, max(s_max, 1.0), delay),
              "phase_crossover_rad_s": w180, "s_max_from_margin": s_max_gm,
              "s_needed_at_v_low": s_need, "clamp_short": s_max_gm < s_need,
              "pitch_at_v_ref": _poles(closed_poles(fit1, k_t, k_q, k_ti)),
              "roll_at_v_ref": _poles(roll_poles(roll1, k_phi, k_p))}
    if fit2 is not None:
        s2 = min((v_ref / fit2["ias_kt"]) ** 2, s_max)
        moved = at_speed(fit1, fit2["ias_kt"], fit2["tas_kt"])
        report["pitch_at_v2"] = dict(
            _poles(closed_poles(fit2, k_t, k_q, k_ti, s2)), s=s2,
            gain_margin=loop_margin(fit2, k_t, k_q, k_ti, s2, fit2["delay_s"] + 1.5 * step_s)[0],
            m_de_over_schedule=fit2["m_de"] / moved["m_de"],
            m_alpha_over_schedule=fit2["m_alpha"] / moved["m_alpha"],
            m_q_over_schedule=fit2["m_q"] / moved["m_q"])
    if roll2 is not None:
        s2 = min((v_ref / roll2["ias_kt"]) ** 2, s_max)
        moved = at_speed(roll1, roll2["ias_kt"], roll2["tas_kt"])
        report["roll_at_v2"] = dict(
            _poles(roll_poles(roll2, k_phi, k_p, s2)), s=s2,
            l_da_over_schedule=roll2["l_da"] / moved["l_da"],
            l_p_over_schedule=roll2["l_p"] / moved["l_p"])
    params = {"k_t": k_t, "k_q": k_q, "k_ti": k_ti, "k_turn": k_turn,
              "k_phi": k_phi, "k_p": k_p, "k_pi": k_pi, "v_ref_kias": v_ref,
              "s_min": s_fast, "s_max": max(s_max, 1.0)}
    params = {k: float(v) for k, v in params.items()}
    return params, report


# ----------------------------------------------------------------------
# The sequence
# ----------------------------------------------------------------------
class Abort(Exception):
    """The sequence stops: a guard, the pilot, or a fit it cannot use."""


class TuneSequence:
    """The sequence, flown one host step at a time (see the module's text).
    ``core`` is a ``fixgw.ilbox.core.Core``: the sequence sets its gains as
    it learns them, and flies it between the inputs. ``vy_kias`` is the
    second speed, ``v_low_kias`` and ``v_fast_kias`` the slowest and
    fastest the airplane flies on the core (the schedule's ends).

    ``fit_aside``: each fit runs on a thread of its own, and the sequence
    goes on flying as it did through the free response until the fit is
    done. A host flying a simulator in real time needs it: a fit takes
    seconds, and the surfaces must not stand still meanwhile. Without it
    (the tests, on a model's clock) the fit takes no simulated time."""

    def __init__(self, core, vy_kias, v_low_kias, v_fast_kias, fit_aside=False):
        self.core = core
        self.fit_aside = fit_aside
        self.v2, self.v_low, self.v_fast = float(vy_kias), float(v_low_kias), float(v_fast_kias)
        self.t = 0.0
        self.phase = "start"
        self.done = False
        self.trace = []             # (t, phase, pitch, roll, q, p, ias, vs, de, da), every step
        self.result = {"status": "running", "pitch_inputs": [], "roll_inputs": [],
                       "phases": [], "vy_kias": self.v2, "v_low_kias": self.v_low,
                       "v_fast_kias": self.v_fast}
        self._x = None
        self._de = self._da = 0.0
        # From scratch: no gain of anyone's, until the fits set them.
        self._set({k: 0.0 for k in GAINS})
        self._gen = self._run()
        next(self._gen)

    # The host's side ---------------------------------------------------
    def step(self, x, dt):
        """One host step: the surfaces to write, or None once it has let go."""
        if self.done:
            return None
        if dt <= 0.0:                       # the simulator paused: hold the surfaces
            return self._de, self._da
        self.t += dt
        self._x, self._dt = x, dt
        try:
            if abs(x.get("yoke_p", 0.0)) > HANDS or abs(x.get("yoke_r", 0.0)) > HANDS:
                raise Abort("the pilot took the controls")
            out = self._gen.send(x)
        except StopIteration:
            return self._finish("done", "")
        except Abort as exc:
            return self._finish("stopped", str(exc))
        self._de, self._da = out
        self.trace.append((round(self.t, 3), self.phase, x["pitch"], x["roll"], x["q"], x["p"],
                           x["ias"], x["vs"], out[0], out[1]))
        return out

    def hand_over(self, x, dt, pitch_c):
        """Once the sequence is done: the core, on the gains it set, holds
        ``pitch_c`` and the wings level, a step at a time, until the host
        hands the airplane to the next pilot. The surfaces, or None once the
        core has let go."""
        if not self.done or self.result.get("status") != "done":
            return None
        if dt <= 0.0:
            return self._de, self._da
        self._x, self._dt = x, dt
        try:
            out = self._core(pitch_c)
        except Abort:
            return None
        self._de, self._da = out
        return out

    def _finish(self, status, why):
        self.core.step(engage=0)
        self.done = True
        self.result["status"] = status
        self.result["why"] = why
        self.result["seconds"] = round(self.t, 2)
        self._phase("end")
        return None

    def _phase(self, name):
        self.phase = name
        self.result["phases"].append((name, round(self.t, 2)))

    # The pieces --------------------------------------------------------
    def _open(self, seconds, de0, da0, pitch_in=None, roll_in=None, hold=None, pitch_c=None,
              more=None):
        """One axis open loop, at ``de0`` or ``da0`` plus an input, for
        ``seconds``, and the other held by the core at ``pitch_c`` and wings
        level (``hold`` "pitch" or "roll"), or both open (``hold`` None); the
        samples, the first at the input's start. ``more()``, while true, keeps
        it going past ``seconds``. The core lets go at the end,
        so that its next hold starts bumpless from the surfaces as flown."""
        self.core.step(engage=0)
        x0 = self._x
        theta0 = x0["pitch"]
        pitch_c = theta0 if pitch_c is None else pitch_c
        t0 = self.t
        # With the pitch open, the core's air-data response check (a pitch
        # move with no VS to match) would judge the input, not the air data:
        # on the c172 at Vy it let go in the 3-2-1-1. It is off for the input,
        # and back for every hold.
        rc = self.core.params.rc_pitch_deg
        if hold == "roll":
            self.core.params.rc_pitch_deg = 180.0
        try:
            out = yield from self._flown(seconds, de0, da0, pitch_in, roll_in, hold, pitch_c, more,
                                         theta0, t0)
        finally:
            self.core.params.rc_pitch_deg = rc
        self.core.step(engage=0)
        return out

    def _flown(self, seconds, de0, da0, pitch_in, roll_in, hold, pitch_c, more, theta0, t0):
        out = []
        while self.t - t0 < seconds - 1e-9 or (more is not None and more()):
            t = self.t - t0
            if hold is not None:
                core_de, core_da = self._core(pitch_c)
            de = core_de if hold == "pitch" else de0 + ((pitch_in(t) or 0.0) if pitch_in else 0.0)
            da = core_da if hold == "roll" else da0 + ((roll_in(t) or 0.0) if roll_in else 0.0)
            x = yield de, da
            out.append(Sample(self.t - t0, x, de, da))
            if abs(x["pitch"] - theta0) > GUARD_PITCH_DEG:
                raise Abort("pitch %.1f deg off the input's start" % (x["pitch"] - theta0))
            if abs(x["roll"]) > GUARD_BANK_DEG:
                raise Abort("bank %.1f deg" % x["roll"])
            if not self.v_low <= x["ias"] <= self.v_fast:
                raise Abort("IAS %.0f kt outside %.0f to %.0f" % (x["ias"], self.v_low, self.v_fast))
        return out

    def _core(self, pitch_c, bank_c=0.0):
        x, dt = self._x, self._dt
        c = self.core
        out = c.step(dt=dt, engage=1, pitch_cmd=pitch_c, bank_cmd=bank_c,
                     theta=x["pitch"], phi=x["roll"], att_age=0.0, q=x["q"], p=x["p"], rate_age=0.0,
                     ias_kt=x["ias"], tas_kt=x["tas_ms"] / KT_MPS, airspeed_age=0.0,
                     alt_ft=x["alt"], vs_fpm=x["vs"], air_age=0.0, aoa=0.0, aoa_age=-1.0,
                     aoa_agrees=0, de_now=self._de, da_now=self._da, override=0)
        if not out.engaged:
            raise Abort("the core let go: %s" % c.reason_text(out.reason))
        return out.de, out.da

    def _hold(self, seconds, pitch_c):
        """The core holds ``pitch_c`` and the wings level for ``seconds``."""
        t0 = self.t
        out = self._core(pitch_c)
        while True:
            yield out
            if self.t - t0 >= seconds - 1e-9:
                return
            out = self._core(pitch_c)

    def _transit(self, v_kias):
        """Pitch alone to ``v_kias``, on the core: the pitch command follows
        the speed's error and its integral, at no more than ``TRANSIT_RATE``,
        until the speed has held its band. The integral stops while the
        command is at a limit."""
        theta_i = theta_c = self._x["pitch"]
        lo, hi = TRANSIT_PITCH
        t0 = steady = self.t
        while True:
            err = self._x["ias"] - v_kias
            want = theta_i + TRANSIT_KV * err
            if lo < want < hi:
                theta_i += TRANSIT_KI * err * self._dt
            want = max(lo, min(hi, want))
            step = TRANSIT_RATE * self._dt
            theta_c += max(-step, min(step, want - theta_c))
            if abs(err) > SPEED_BAND_KT:
                steady = self.t
            if self.t - steady >= STEADY_S:
                return theta_c
            if self.t - t0 > TRANSIT_S:
                raise Abort("did not settle at %.0f KIAS in %.0f s (IAS %.0f)"
                            % (v_kias, TRANSIT_S, self._x["ias"]))
            yield self._core(theta_c)

    def _identify(self, axis, pitch_c=None, hold=None, between=None):
        """One axis's input, about the surfaces as they are, made bigger
        until the response is big enough to fit, and its fit. ``hold``: the
        core holds the other axis through it; ``between``: the core holds
        both at ``pitch_c`` between tries (otherwise hands off)."""
        if axis == "pitch":
            shape, unit, amp, enough = doublet_3211, PITCH_DT_S, PITCH_AMP0, PITCH_Q_ENOUGH
            seconds = 7 * unit + PITCH_FREE_S
        else:
            shape, unit, amp, enough = doublet_121, ROLL_DT_S, ROLL_AMP0, ROLL_P_ENOUGH
            seconds = 4 * unit + ROLL_FREE_S
        while True:
            def u(t, a=amp):
                return shape(t, unit, a)
            de0, da0 = self._de, self._da
            if axis == "pitch":
                got = yield from self._open(seconds, de0, da0, pitch_in=u, hold=hold, pitch_c=pitch_c)
                peak = max(abs(s.q - got[0].q) for s in got)
            else:
                got = yield from self._open(seconds, de0, da0, roll_in=u, hold=hold, pitch_c=pitch_c)
                peak = max(abs(s.p - got[0].p) for s in got)
            if peak >= enough or amp * 2 > AMP_MAX:
                break
            self.result[axis + "_inputs"].append({"amp": amp, "peak": peak, "fitted": False})
            amp *= 2
            if between:
                yield from self._hold(HOLD_S, pitch_c)
            else:
                yield from self._open(SETTLE_S, self._de, self._da, hold=hold, pitch_c=pitch_c)
        fit = yield from self._fit(fit_pitch if axis == "pitch" else fit_roll, got,
                                   hold=hold, pitch_c=pitch_c)
        fit["amp"], fit["peak"] = amp, peak
        self.result[axis + "_inputs"].append({"amp": amp, "peak": peak, "fitted": True})
        r2 = min(fit["r2_q"], fit["r2_theta"]) if axis == "pitch" else min(fit["r2_p"], fit["r2_phi"])
        if r2 < MIN_R2:
            raise Abort("the %s fit is poor (r-squared %.2f)" % (axis, r2))
        if axis == "pitch" and not (fit["m_de"] > 0 and fit["m_alpha"] < 0):
            raise Abort("the pitch fit is not a stable airframe (M_alpha %.2f, M_de %.2f)"
                        % (fit["m_alpha"], fit["m_de"]))
        if axis == "roll" and not fit["l_da"] > 0:
            raise Abort("the roll fit has no aileron (L_da %.2f)" % fit["l_da"])
        return fit

    def _fit(self, fit, samples, **flying):
        """``fit(samples)``, aside on a thread while the airplane flies on as
        it was (``_open``'s ``flying``), or at once."""
        if not self.fit_aside:
            return fit(samples)
        got = {}

        def run():
            try:
                got["fit"] = fit(samples)
            except Exception as exc:        # noqa: BLE001 -- the sequence stops on it
                got["error"] = exc
        aside = threading.Thread(target=run, name="tune-fit", daemon=True)
        aside.start()
        t0 = self.t
        yield from self._open(0.0, self._de, self._da, more=aside.is_alive, **flying)
        self.result.setdefault("fit_seconds", []).append(round(self.t - t0, 2))
        if "error" in got:
            raise Abort("the fit failed: %r" % got["error"])
        return got["fit"]

    def _set(self, params):
        for k, v in params.items():
            setattr(self.core.params, k, float(v))

    def _run(self):
        yield None
        x = self._x
        if abs(x["roll"]) > 10.0 or abs(x["q"]) > 2.0 or abs(x["p"]) > 5.0:
            raise Abort("not trimmed: bank %.1f deg, pitch rate %.1f deg/s, roll rate %.1f deg/s"
                        % (x["roll"], x["q"], x["p"]))
        if x["ias"] <= self.v2 + 2 * SPEED_BAND_KT:
            raise Abort("start at the reference speed, above Vy (IAS %.0f)" % x["ias"])
        self.result["v1_trim"] = {"ias_kt": x["ias"], "pitch": x["pitch"]}
        # 1. At the reference speed, on the pilot's trim: roll first, hands
        # off; then pitch, with the core holding the wings level on the roll
        # gains (an airframe left hands off rolls away slowly).
        self._phase("settle")
        yield from self._open(SETTLE_S, 0.0, 0.0)
        theta1 = self._x["pitch"]
        self._phase("roll at v_ref")
        r1 = yield from self._identify("roll")
        k_phi, k_p, k_pi = roll_gains(r1)
        self._set({"k_phi": k_phi, "k_p": k_p, "k_pi": k_pi, "v_ref_kias": r1["ias_kt"],
                   "s_min": 1.0, "s_max": 1.0})
        self._phase("pitch at v_ref")
        p1 = yield from self._identify("pitch", theta1, hold="roll")
        # 2. The first gains, from the reference speed's fits: the core holds.
        params, _report = set_gains(p1, r1, self.v_low, self.v_fast)
        self._set(params)
        self.result.update(first=params, fits={"pitch_v_ref": p1, "roll_v_ref": r1})
        self._phase("hold")
        yield from self._hold(HOLD_S, theta1)
        # 3. The second speed, on pitch alone, and the inputs again, each with
        # the core holding the other axis.
        self._phase("to vy")
        theta2 = yield from self._transit(self.v2)
        self._phase("pitch at vy")
        p2 = yield from self._identify("pitch", theta2, hold="roll", between=True)
        self._phase("hold")
        yield from self._hold(HOLD_S, theta2)
        self._phase("roll at vy")
        r2 = yield from self._identify("roll", theta2, hold="pitch", between=True)
        self._phase("hold")
        yield from self._hold(HOLD_S, theta2)
        # 4. The final gains, and the report on the schedule.
        params, report = set_gains(p1, r1, self.v_low, self.v_fast, p2, r2)
        self._set(params)
        self.result.update(params=params, report=report)
        self.result["fits"].update(pitch_vy=p2, roll_vy=r2)
        # 5. The core holds on them, and the sequence lets go: the guidance
        # computer takes it from there.
        self._phase("hold, final gains")
        yield from self._hold(HOLD_S, theta2)


def jsonable(o):
    """``o`` with numpy's numbers as Python's, and non-finite as None."""
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return float(o) if math.isfinite(o) else None
    return o


def params_of(record):
    """The core's parameters from a tune record (``TuneSequence.result``)
    or a plain mapping of them."""
    p = record.get("params", record)
    if record.get("status") not in (None, "done"):
        raise ValueError("the tune did not finish: %s" % record.get("why"))
    return {k: float(v) for k, v in p.items()}
