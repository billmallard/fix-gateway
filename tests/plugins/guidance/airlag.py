#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Flight phases for the air-data check (AIRLAG1, fix-gateway#832).
#
"""The sensors an air-data check sees in a takeoff, a go-around, an engage
in a pull or a pushover, and a pilot's pitch trim with the autopilot
holding, as kinematics: a speed along a flight path at a pitch, every 0.1 s.

- **The accelerometers** read the specific force on the body's axes, wings
  level: ``ANORM`` on the normal axis, ``(-ax sin(pitch) + (az + g)
  cos(pitch)) / g``, and ``ALONG`` on the forward axis, ``(ax cos(pitch) +
  (az + g) sin(pitch)) / g``, ``ax`` and ``az`` the airplane's horizontal
  and vertical acceleration. So ``ANORM`` is ``cos(pitch)`` in steady flight
  and the acceleration along the body moves it, as on a real airframe.
- **The VSI** is a first-order lag of the path's vertical speed by ``lag``
  s, started caught up 10 s before the phase.

A row is ``(t, vsi, path, anorm, along, pitch)``: s, fpm, fpm, g, g, deg."""

import math

G = 9.80665
KT = 0.514444               # m/s per knot
FPM = 0.00508               # m/s per fpm
DT = 0.1


def _lag(x, target, tau):
    return x + (target - x) * (1.0 - math.exp(-DT / tau))


def takeoff(accel_kts=5.5, ground_pitch=1.0, vr=70.0, climb_deg=7.5, climb_accel=1.2):
    """(t, speed m/s, path deg, pitch deg) from brake release for 60 s: the
    roll at ``accel_kts``, rotation at ``vr`` at 3 deg/s to 4 deg above
    the climb's path, which follows 1.5 s later on a 1.5 s lag, and the
    acceleration falling to ``climb_accel`` m/s/s over 4 s."""
    out, t, v, path, pitch, rot = [], 0.0, 0.0, 0.0, ground_pitch, None
    while t < 60.0:
        a = accel_kts * KT
        if rot is None and v >= vr * KT:
            rot = t
        if rot is not None:
            pitch = min(ground_pitch + 3.0 * (t - rot), climb_deg + 4.0)
            if t - rot > 1.5:
                path = _lag(path, climb_deg, 1.5)
            a += (climb_accel - a) * min(1.0, (t - rot) / 4.0)
        v += a * DT
        out.append((t, v, path, pitch))
        t += DT
    return out


def go_around(v0=80.0, path0=-3.0, climb_deg=5.0, accel=1.5, flaps_at=12.0):
    """(t, speed, path, pitch) for 60 s from the go-around's press: the pitch
    to 4 deg above the climb's path at 3 deg/s, the path following on a
    1.5 s lag, ``accel`` m/s/s for 20 s; the flaps up at ``flaps_at``, the
    nose 2 deg lower over 6 s at a steady path."""
    out, t, v, path, pitch = [], 0.0, v0 * KT, path0, path0 + 3.0
    while t < 60.0:
        want = climb_deg + 4.0 - 2.0 * min(1.0, max(0.0, t - flaps_at) / 6.0)
        pitch += max(-3.0 * DT, min(3.0 * DT, want - pitch))
        if t > 0.5:
            path = _lag(path, climb_deg, 1.5)
        v += (accel if t < 20.0 else 0.3) * DT
        out.append((t, v, path, pitch))
        t += DT
    return out


def manoeuvre(vs_of_t, tas_kt=120.0, seconds=40.0):
    """(t, speed, path, pitch) for a vertical speed ``vs_of_t(t)`` fpm at a
    steady TAS, the pitch the path's (the angle of attack left out)."""
    v = tas_kt * KT
    out = []
    for i in range(int(round(seconds / DT))):
        t = i * DT
        path = math.degrees(math.asin(max(-1.0, min(1.0, vs_of_t(t) * FPM / v))))
        out.append((t, v, path, path))
    return out


def pushover(t):
    """+1,000 to -3,000 fpm at 750 fpm/s from 10 s (ILOOP3's rehearsal)."""
    return 1000.0 - 750.0 * min(max(t - 10.0, 0.0), 4000.0 / 750.0)


def pull(t):
    """-3,000 fpm to level at LVL's recovery, 0.5 g (965 fpm/s), from 10 s."""
    return -3000.0 + 965.0 * min(max(t - 10.0, 0.0), 3000.0 / 965.0)


def sensors(profile, lag=1.0):
    """The rows a check reads over ``profile``, its VSI ``lag`` s behind."""
    rows, vsi = [], None
    for i, (t, v, path, pitch) in enumerate(profile):
        (ta, va, pa, _), (tb, vb, pb, _) = profile[max(0, i - 1)], profile[min(len(profile) - 1, i + 1)]
        ax = (vb * math.cos(math.radians(pb)) - va * math.cos(math.radians(pa))) / (tb - ta)
        az = (vb * math.sin(math.radians(pb)) - va * math.sin(math.radians(pa))) / (tb - ta)
        th = math.radians(pitch)
        anorm = (-ax * math.sin(th) + (az + G) * math.cos(th)) / G
        along = (ax * math.cos(th) + (az + G) * math.sin(th)) / G
        vs = v * math.sin(math.radians(path)) / FPM
        if vsi is None:
            vsi = vs
        vsi = _lag(vsi, vs, lag)
        rows.append((t, vsi, vs, anorm, along, pitch))
    return rows


def judge(check_of, rows, start, ref="ANORM", seconds=30.0, use_along=True):
    """A check started at ``start`` over ``rows`` for ``seconds``, on the
    flight path (``ref`` "path") or the accelerometers: the first loss as
    (t, text), or None."""
    check = None
    for t, vsi, path, anorm, along, pitch in rows:
        if t < start - 1e-9:
            continue
        if t > start + seconds:
            break
        if check is None:
            check = check_of(t)
        if ref == "path":
            why = check.check(vsi, t, geo=path)
        elif use_along:
            why = check.check(vsi, t, anorm=anorm, pitch=pitch, along=along)
        else:
            why = check.check(vsi, t, anorm=anorm, pitch=pitch)
        if why:
            return t, why
    return None
