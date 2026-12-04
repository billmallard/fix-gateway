#  Copyright (c) 2026 MakerPlane contributors
#
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.

"""Fault injectors for one lane's sensor output.

A fault names a truth channel, a window [start, end) in seconds from the
start of the run (no end: to the end of the run), and a type.  Outside its
window a fault does nothing, so the end of the window is the recovery.

Every type but ``dropout`` and ``health`` keeps the output looking healthy:
the value is sent on time with whatever validity the protocol carries set
good.  That is the misleading case a comparator has to catch.

    drift      rate (units/s): value + rate * (t - start)
    bias       offset: value + offset, a step at start
    freeze     the value at start, sent unchanged and valid
    latency    delay (s): the truth of delay seconds ago
    noise      sigma, tau (s, default 0), seed: Gaussian noise; tau > 0 makes
               it a first-order Gauss-Markov process, correlated over tau
    turbulence the same as noise with tau defaulting to 2 s
    dropout    nothing is sent for the channel (and so for every channel its
               message carries: see wire.py)
    health     the value is untouched; the protocol's health flag says the
               sensor has failed (DroneCAN NodeStatus, MAVLink SYS_STATUS).
               ONSPEED has no such flag, so a health fault on it is refused.

Faults on one channel apply in the order listed, latency reading the truth
history, so ``[latency 10 s, bias 50 ft]`` is a late and offset altitude.
"""

import bisect
import math
import random

from fixgw.tools.lanesim.truth import CHANNELS

TYPES = {
    "drift": {"rate"},
    "bias": {"offset"},
    "freeze": set(),
    "latency": {"delay"},
    "noise": {"sigma"},
    "turbulence": {"sigma"},
    "dropout": set(),
    "health": set(),
}
OPTIONAL = {"noise": {"tau", "seed"}, "turbulence": {"tau", "seed"}}
COMMON = {"type", "channel", "start", "end", "lane"}

# Seconds of truth kept for latency faults.
HISTORY_S = 60.0


class Fault:
    def __init__(self, spec):
        spec = dict(spec)
        kind = spec.get("type")
        if kind not in TYPES:
            raise ValueError(
                "fault type '{}' is not one of {}".format(kind, ", ".join(sorted(TYPES)))
            )
        channel = spec.get("channel")
        if kind != "health" and channel not in CHANNELS:
            raise ValueError("fault channel '{}' is not a truth channel".format(channel))
        missing = TYPES[kind] - set(spec)
        if missing:
            raise ValueError("{} fault needs {}".format(kind, ", ".join(sorted(missing))))
        unknown = set(spec) - TYPES[kind] - OPTIONAL.get(kind, set()) - COMMON
        if unknown:
            raise ValueError("{} fault: unknown field(s) {}".format(kind, sorted(unknown)))
        self.type = kind
        self.channel = channel
        self.start = float(spec.get("start", 0.0))
        self.end = None if spec.get("end") is None else float(spec["end"])
        if self.end is not None and self.end <= self.start:
            raise ValueError("{} fault ends before it starts".format(kind))
        self.params = {k: spec[k] for k in TYPES[kind] | OPTIONAL.get(kind, set()) if k in spec}
        if kind in ("noise", "turbulence"):
            self.tau = float(self.params.get("tau", 2.0 if kind == "turbulence" else 0.0))
            self.sigma = float(self.params["sigma"])
            self.rng = random.Random(self.params.get("seed", 0))
        self._state = None
        self._held = None

    def active(self, t):
        return t >= self.start and (self.end is None or t < self.end)

    def deviation_at(self, t):
        """The scripted deviation of drift and bias at t: what a judge
        expects between this lane and truth.  None for the other types."""
        if not self.active(t):
            return 0.0
        if self.type == "drift":
            return float(self.params["rate"]) * (t - self.start)
        if self.type == "bias":
            return float(self.params["offset"])
        return None

    def apply(self, t, value, history):
        if not self.active(t):
            self._held = None
            self._state = None
            return value
        if value is None:
            return None
        kind = self.type
        if kind in ("drift", "bias"):
            return value + self.deviation_at(t)
        if kind == "freeze":
            if self._held is None:
                self._held = value
            return self._held
        if kind == "latency":
            return history.at(self.channel, t - float(self.params["delay"]))
        if kind in ("noise", "turbulence"):
            return value + self._noise(t)
        if kind == "dropout":
            return None
        return value  # health: the value is sane, only the flag lies

    def _noise(self, t):
        if self.tau <= 0:
            return self.rng.gauss(0.0, self.sigma)
        if self._state is None:
            self._state = (t, self.rng.gauss(0.0, self.sigma))
            return self._state[1]
        t0, x = self._state
        # Exact discretisation of a first-order Gauss-Markov process: the
        # variance stays sigma^2 whatever the step.
        a = math.exp(-max(t - t0, 0.0) / self.tau)
        x = a * x + math.sqrt(1 - a * a) * self.rng.gauss(0.0, self.sigma)
        self._state = (t, x)
        return x


class History:
    """The truth of the last HISTORY_S seconds, per channel, for latency."""

    def __init__(self):
        self.t = []
        self.rows = []

    def add(self, t, values):
        self.t.append(t)
        self.rows.append(values)
        while self.t and self.t[0] < t - HISTORY_S:
            self.t.pop(0)
            self.rows.pop(0)

    def at(self, channel, t):
        """Linear interpolation; before the first sample, the first sample."""
        if not self.t:
            return None
        i = bisect.bisect_right(self.t, t)
        if i == 0:
            return self.rows[0].get(channel)
        if i == len(self.t):
            return self.rows[-1].get(channel)
        t0, t1 = self.t[i - 1], self.t[i]
        v0, v1 = self.rows[i - 1].get(channel), self.rows[i].get(channel)
        if v0 is None or v1 is None or t1 == t0:
            return v0
        if channel == "heading" and abs(v1 - v0) > 180:
            return v0  # do not interpolate across north
        return v0 + (v1 - v0) * (t - t0) / (t1 - t0)


class FaultSet:
    """All faults on one lane's output."""

    def __init__(self, specs=()):
        self.faults = [Fault(s) for s in specs or ()]
        self.history = History()

    def apply(self, t, truth):
        """(values, health_failed) for this lane at t.  A dropped channel
        reads None."""
        self.history.add(t, truth)
        out = dict(truth)
        for f in self.faults:
            if f.channel is not None and f.channel in out:
                out[f.channel] = f.apply(t, out[f.channel], self.history)
        failed = any(f.type == "health" and f.active(t) for f in self.faults)
        return out, failed

    def expected_deviation(self, channel, t):
        """Sum of the scripted drift and bias on a channel at t."""
        return sum(
            f.deviation_at(t) or 0.0
            for f in self.faults
            if f.channel == channel and f.type in ("drift", "bias")
        )

    def types(self):
        return {f.type for f in self.faults}
