#  SPDX-License-Identifier: GPL-2.0-or-later
"""The basis of the fuel projections: fuel per nautical mile (FUELRING2,
AER-8913, fix-gateway#680).

pyEfis ``docs/fuel_range_rings.md`` (FUELRING1, ratified by Bill 2026-12-24,
D1 and D2) is the design; its section 1.4 is the rule and section 7 the key.
``FUELDEST`` and ``FUELRNG`` charge the miles to go at a fuel per mile taken
from the last settled stretch of flight, never at this instant's flow over
this instant's groundspeed: that charged the climb's fuel per mile to every
remaining mile and read up to 29 gal low one minute after takeoff.

``FUELEST`` says which basis is in use.  Exactly one bit is set:

- SETTLED: the last 2 minutes were settled, and the basis is their mean flow
  over their mean groundspeed.
- HELD: a settled basis, held while the flight is not settled (a climb, a
  descent, a turn, a power change).  Only the rate is held: ``FUELREM`` stays
  live.
- PLANNED: before the first settle, the configured cruise flow over the
  configured cruise TAS plus this instant's wind component (``GS - TAS``).
- NO BASIS: before the first settle with no cruise numbers, or without a
  fresh ``GS`` and ``TAS`` for them.  ``FUELDEST`` and ``FUELRNG`` fail.

"Settled" over the window: every sample fresh and no more than ``gap_s``
apart, every ``|VS|`` under ``vs_fpm``, every flow within ``flow_frac`` of
the window's mean, every track within ``track_deg`` of its mean (the Safety
and Compliance review's S9: a turn restarts the window), and a mean
groundspeed of at least ``min_gs_kt``, so a run-up or a straight taxi never
settles.  Every threshold is a tuning value, not a decision.

The basis lives in this process only.  The engine run's end clears it (the
next flight starts over), and so does a restart.
"""

import math
from collections import deque

SETTLED = 0x01
HELD = 0x02
PLANNED = 0x04
NO_BASIS = 0x08

#: Tuning values (section 1.1), checked on the spike's run-2 recording.
WINDOW_S = 120.0
VS_FPM = 300.0
FLOW_FRAC = 0.10
TRACK_DEG = 30.0
MIN_GS_KT = 40.0
#: Samples further apart than this break the window, as a stale one does.
GAP_S = 3.0


def _angle(a, b):
    """The unsigned difference of two bearings, deg."""
    return abs((a - b + 180.0) % 360.0 - 180.0)


class Basis:
    def __init__(self, cruise_ff_gph=None, cruise_tas_kt=None, window_s=WINDOW_S,
                 vs_fpm=VS_FPM, flow_frac=FLOW_FRAC, track_deg=TRACK_DEG,
                 min_gs_kt=MIN_GS_KT, gap_s=GAP_S):
        self.cruise_ff = None if cruise_ff_gph is None else float(cruise_ff_gph)
        self.cruise_tas = None if cruise_tas_kt is None else float(cruise_tas_kt)
        self.window_s = float(window_s)
        self.vs_fpm = float(vs_fpm)
        self.flow_frac = float(flow_frac)
        self.track_deg = float(track_deg)
        self.min_gs_kt = float(min_gs_kt)
        self.gap_s = float(gap_s)
        self._window = deque()       # (t, flow, gs, vs, track)
        self.settled = False
        self.held = None             # gal/nm from the last settled window

    def reset(self):
        """The engine run ended: the next flight starts with no basis."""
        self._window.clear()
        self.settled = False
        self.held = None

    def sample(self, now, flow, gs, vs, track):
        """One sample of each input, once a tick.  Each is (value, fresh):
        a stale one, or a step longer than gap_s, starts the window over."""
        w = self._window
        if not all(fresh for _, fresh in (flow, gs, vs, track)):
            w.clear()
            self.settled = False
            return
        if w and not 0.0 <= now - w[-1][0] <= self.gap_s:
            w.clear()
        w.append((now, float(flow[0]), float(gs[0]), float(vs[0]), float(track[0])))
        while now - w[0][0] > self.window_s:
            w.popleft()
        self.settled = self._settled()
        if self.settled:
            n = len(w)
            self.held = (sum(s[1] for s in w) / n) / (sum(s[2] for s in w) / n)

    def _settled(self):
        w = self._window
        if len(w) < 2 or w[-1][0] - w[0][0] < 0.95 * self.window_s:
            return False
        n = len(w)
        flow = sum(s[1] for s in w) / n
        gs = sum(s[2] for s in w) / n
        if flow <= 0.0 or gs < self.min_gs_kt:
            return False
        if any(abs(s[3]) >= self.vs_fpm or abs(s[1] - flow) > self.flow_frac * flow for s in w):
            return False
        x = sum(math.cos(math.radians(s[4])) for s in w)
        y = sum(math.sin(math.radians(s[4])) for s in w)
        if math.hypot(x, y) < 1e-9 * n:
            return False
        mean = math.degrees(math.atan2(y, x))
        return all(_angle(s[4], mean) <= self.track_deg for s in w)

    def current(self, gs=None, tas=None):
        """(FUELEST, gal per nm or None, old, bad).  ``gs`` and ``tas``:
        (value, old, bad, fail, written), only read for PLANNED, whose flags
        they become."""
        if self.held is not None:
            return (SETTLED if self.settled else HELD), self.held, False, False
        if self.cruise_ff is not None and self.cruise_tas is not None:
            if gs is not None and tas is not None:
                g, g_old, g_bad, g_fail, g_written = gs
                t, t_old, t_bad, t_fail, t_written = tas
                speed = self.cruise_tas + (g - t)
                if (g_written and t_written and not (g_fail or t_fail) and speed > 0.0
                        and self.cruise_ff > 0.0):
                    return PLANNED, self.cruise_ff / speed, g_old or t_old, g_bad or t_bad
        return NO_BASIS, None, False, False
